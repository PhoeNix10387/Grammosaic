"""Explicit, lazy Qwen services over the selected releases; keyword paths stay independent."""

import json
import logging
import os
import sqlite3
import threading
import time
from concurrent.futures import CancelledError
from pathlib import Path

from research_literature.errors import RetrievalDeviceError, SemanticRetrievalUnavailable
from research_literature.search.profile import PROFILE as LITERATURE_PROFILE

from grammosaic.assistant.retrieval_metrics import stage
from grammosaic.assistant.variables.index import TEXT_POLICY, VariableIndex, sha256
from grammosaic.assistant.variables.retrieval_profile import VARIABLE_PROFILE
from grammosaic.assistant.variables.search import VariableSearch, lexical_signature
from grammosaic.config import variable_search_root
from grammosaic.data.sources.frozen import signature

logger = logging.getLogger(__name__)


def _literature_encoder_slot():
    # Per-query instructions and reranking do not change the embedding weights.
    ignored = {"id", "instruction", "reranker"}
    def settings(profile):
        return {k: v for k, v in profile.items() if k not in ignored}
    if settings(LITERATURE_PROFILE) == settings(VARIABLE_PROFILE):
        return "_encoder"
    return "_literature_encoder"


class Retrieval:
    def __init__(self, config, *, catalog=None):
        self.config = config
        self.catalog = catalog
        self.root = variable_search_root(config)
        self.manifest = None
        self._index = self._encoder = self._reranker = self._literature_encoder = None
        self._status_lock = threading.Lock()
        self._manifest_lock = threading.Lock()
        self._verified_lexical = None
        self._verified_keywords = {}
        self._load_lock = threading.RLock()
        self._closing = threading.Event()
        self._state = "idle"
        self._stage = "尚未加载检索资源"
        self._started = self._finished = None
        self._error = None
        self._keyword_state = self._semantic_state = "not_checked"
        self._unavailable_encoders = set()
        self._device_unreliable = False

    def status(self):
        with self._status_lock:
            elapsed = (
                (self._finished or time.monotonic()) - self._started
                if self._started is not None
                else 0.0
            )
            return {
                "state": self._state,
                "stage": self._stage,
                "elapsed_seconds": round(elapsed, 1),
                "error": self._error,
                "keyword_state": self._keyword_state,
                "semantic_state": self._semantic_state,
            }

    @property
    def lexical_only(self):
        """An explicitly CPU-only deployment does not promise semantic retrieval."""
        return os.environ.get("CUDA_VISIBLE_DEVICES") in ("", "-1")

    def known_unavailable(self):
        """Report established operational facts without initializing an index or encoder."""
        if self.lexical_only or self._device_unreliable:
            reason = (
                "GPU transfer mismatch" if self._device_unreliable else "No CUDA device exposed"
            )
            return {
                name: f"{reason}. Use {fallback}."
                for name, fallback in (("variables.semantic", "variables.keyword"),
                                       ("literature.hybrid", "literature.keyword"))
            }
        with self._status_lock:
            unavailable = {}
            if self._semantic_state in {"unavailable", "failed"} or self._unavailable_encoders & {
                "_encoder", "_reranker"
            }:
                unavailable["variables.semantic"] = "Variable semantic retrieval unavailable."
            if _literature_encoder_slot() in self._unavailable_encoders:
                unavailable["literature.hybrid"] = "Literature embedding service unavailable."
            return unavailable

    def stop_warmup(self):
        """Leave the current library call to finish, then skip all further loads."""
        self._closing.set()

    def warmup_library(self):
        """Prime only the selected public catalogue and mapping, never a study's reads."""
        from research_literature.search.knowledge_base import LiteratureKnowledgeBase

        root = self.config.literature_root
        if self._closing.is_set() or not (root / "current.json").is_file():
            return
        started = time.monotonic()
        try:
            with LiteratureKnowledgeBase(root) as library:
                if library.release.get("empty") or self._closing.is_set():
                    return
                library.index.probe()
                if not self.lexical_only and self.status()["semantic_state"] == "ready":
                    _ = library.index.vectors
        except Exception:
            # The library is optional. A missing or partial installation must
            # never prevent searches in the independent measurement catalogue.
            logger.warning("Optional literature warmup incomplete", exc_info=True)
        else:
            logger.info("Literature warmup finished in %.2fs", time.monotonic() - started)

    def release(self):
        """Drop model and index references after all consumers have joined."""
        with self._load_lock:
            self._encoder = self._reranker = self._literature_encoder = self._index = None

    def _check_open(self):
        if self._closing.is_set():
            raise CancelledError

    def _report(self, stage):
        self._check_open()
        with self._status_lock:
            self._stage = stage
        logger.info("Retrieval warmup: %s", stage)

    def warmup(self):
        """Prime installed public resources without reading any study or changing indexes."""
        with self._load_lock:
            if self.status()["state"] == "ready":
                if self._verified_keywords:
                    self.keyword_index()
                return
            with self._status_lock:
                self._state = "loading"
                self._stage = "核查现有变量索引"
                self._started = time.monotonic()
                self._finished = None
                self._error = None
            logger.info("Retrieval warmup: 核查现有变量索引")
            try:
                self._check_open()
                self.keyword_index()
                self._check_open()
                if self.lexical_only:
                    with self._status_lock:
                        self._state = "ready"
                        self._semantic_state = "unavailable"
                        self._stage = "关键词检索已就绪"
                        self._finished = time.monotonic()
                    return
                try:
                    self.check()
                except (OSError, ValueError, KeyError, sqlite3.Error):
                    with self._status_lock:
                        self._state = "ready"
                        self._semantic_state = "unavailable"
                        self._stage = "关键词检索已就绪；兼容的语义索引尚未安装"
                        self._finished = time.monotonic()
                    return
                self._check_open()
                embedding = self.encoder()
                self._check_open()
                ranking = self.encoder(True)
                self._report("读取并核验现有变量索引")
                if self._index is None:
                    self._index = VariableIndex(self.manifest_path.parent)
                self._report("预热查询编码和候选重排")
                for model in (embedding, ranking):
                    self._check_open()
                    if prepare := getattr(model, "warmup", None):
                        prepare()
            except CancelledError:
                logger.info("Retrieval warmup cancelled during service shutdown")
                return
            except SemanticRetrievalUnavailable:
                with self._status_lock:
                    self._state = "ready"
                    self._semantic_state = "unavailable"
                    if not self._device_unreliable:
                        self._stage = "关键词检索已就绪；语义检索环境未就绪"
                    self._finished = time.monotonic()
                return
            except Exception:
                with self._status_lock:
                    self._state = "failed"
                    self._semantic_state = "failed"
                    if self._keyword_state != "ready":
                        self._keyword_state = "failed"
                    self._error = (
                        "语义检索资源加载失败；关键词检索仍可使用。请检查服务日志。"
                        if self._keyword_state == "ready"
                        else "检索资源加载失败，请检查服务日志。"
                    )
                    self._finished = time.monotonic()
                raise
            with self._status_lock:
                self._state = "ready"
                self._keyword_state = self._semantic_state = "ready"
                self._stage = "检索资源已就绪"
                self._finished = time.monotonic()
            logger.info("Retrieval warmup ready in %.1f seconds", self.status()["elapsed_seconds"])

    def load(self):
        if self.manifest is not None:
            return
        with self._manifest_lock:
            if self.manifest is not None:
                return
            self.pointer = (self.root / "current.json").read_bytes()
            pointer = json.loads(self.pointer)
            relative = Path(pointer["release"]) / "manifest.json"
            self.manifest_path = (self.root / relative).resolve()
            if not self.manifest_path.is_relative_to(self.root.resolve()):
                raise ValueError("Invalid variable release path")
            if sha256(self.manifest_path) != pointer["manifest_sha256"]:
                raise ValueError("Variable release changed")
            self.lexical_path = self.manifest_path.parent / "lexical.sqlite"
            self.manifest = json.loads(self.manifest_path.read_text())

    def check(self):
        self.load()
        if (
            self.manifest.get("text_policy") != TEXT_POLICY
            or self.manifest.get("profile") != VARIABLE_PROFILE
        ):
            raise ValueError("Install vectors built from structured measurement discovery")
        if (self.root / "current.json").read_bytes() != self.pointer:
            raise ValueError("Variable release changed")
        stamp = signature(self.lexical_path)
        if stamp != self._verified_lexical:
            if (sha256(self.lexical_path) != self.manifest["lexical_sha256"]
                    or signature(self.lexical_path) != stamp):
                raise ValueError("Variable lexical index changed")
            self._verified_lexical = stamp
        self._check_catalogue(self.lexical_path)

    def _check_catalogue(self, path):
        from grammosaic.assistant.variables.search import verify_lexical

        if self.catalog is None:
            from grammosaic.data.variables.catalog import FoundationCatalog

            self.catalog = FoundationCatalog(self.config.research_data_root)
        self.catalog.check()
        stamp = (lexical_signature(path), self.catalog.fingerprint)
        if self._verified_keywords.get(path) != stamp:
            verify_lexical(path, self.catalog.fingerprint)
            if stamp != (lexical_signature(path), self.catalog.fingerprint):
                raise ValueError("Search index changed during verification")
            self._verified_keywords[path] = stamp

    def keyword_index(self, *, local_build=False):
        """Preflight and warmup only read. Local development queries may build their own copy."""
        from grammosaic.assistant.variables.search import (
            build_foundation_lexical,
            foundation_lexical_path,
        )
        from grammosaic.data.variables.catalog import FoundationCatalog

        try:
            with self._manifest_lock:
                if self.catalog is None:
                    self.catalog = FoundationCatalog(self.config.research_data_root)
                path = foundation_lexical_path(self.root, self.catalog)
                if not path.is_file():
                    if not (
                        local_build
                        and getattr(self.config, "variable_search_root", None) is None
                        and getattr(self.config, "environment", None) in ("development", "test")
                        and getattr(self.config, "cli_scope", None) != "production"
                        and path.resolve().is_relative_to(self.config.runtime_root.resolve())
                    ):
                        raise FileNotFoundError(
                            f"Missing keyword index {path}. "
                            "Run python -m scripts.ops.install_data_assets"
                        )
                    build_foundation_lexical(self.catalog, path)
                self._check_catalogue(path)
        except (OSError, ValueError, sqlite3.Error):
            with self._status_lock:
                self._keyword_state = "failed"
                if self._state == "ready":
                    self._state = "failed"
                    self._stage = "关键词索引核验失败"
                    self._error = "关键词索引不可用，请核对安装。"
            raise
        with self._status_lock:
            self._keyword_state = "ready"
        return path

    def lexical(self, query, limit, *, scope="definitions"):
        path = self.keyword_index(local_build=True)
        return VariableSearch(path).lexical(query, limit, scope=scope)

    def _cached_encoder(self, attribute):
        if self._device_unreliable:
            raise RetrievalDeviceError("GPU transfer mismatch. Semantic retrieval is unavailable.")
        return getattr(self, attribute)

    def _load_encoder(self, attribute, profile, *, reranker=False):
        from research_literature.search.qwen import QwenEncoder

        if (model := self._cached_encoder(attribute)) is not None:
            return model
        with stage("load_encoder", device=True), self._load_lock:
            model = self._cached_encoder(attribute)
            if model is None:
                label = "重排模型" if reranker else "语义模型"
                try:
                    model = QwenEncoder(
                        self.config.models_root,
                        reranker=reranker,
                        profile=profile,
                        on_stage=lambda stage: self._report(f"{label}：{stage}"),
                    )
                except RetrievalDeviceError:
                    # Both indices use this device. A retry on the same process cannot
                    # establish that previously transferred weights are trustworthy.
                    with self._status_lock:
                        self._device_unreliable = True
                        self._semantic_state = "unavailable"
                        self._stage = "显卡传输校验失败，已停用语义检索，可用关键词查找"
                    logger.error("GPU transfer mismatch, disabling semantic retrieval")
                    raise
                except SemanticRetrievalUnavailable:
                    with self._status_lock:
                        self._unavailable_encoders.add(attribute)
                    raise
                with self._status_lock:
                    self._unavailable_encoders.discard(attribute)
                setattr(self, attribute, model)
            return model

    def encoder(self, reranker=False):
        return self._load_encoder(
            "_reranker" if reranker else "_encoder", VARIABLE_PROFILE, reranker=reranker
        )

    def literature_vector(self, query):
        if _literature_encoder_slot() == "_encoder":
            model = self.encoder()
        else:
            model = self._load_encoder("_literature_encoder", LITERATURE_PROFILE)
        with stage("query_embedding", device=True):
            return model.encode(query, instruction=LITERATURE_PROFILE["instruction"])

    def semantic(self, query, limit, rerank, *, keywords=None, rerank_query=None):
        if self.status()["state"] == "failed":
            raise RuntimeError("Retrieval resource initialization failed; inspect service logs")
        with stage("variable_index"):
            self.check()
            if self._index is None:
                with self._load_lock:
                    if self._index is None:
                        self._index = VariableIndex(self.manifest_path.parent)
        results = self._index.search(
            query,
            self.encoder(),
            limit=limit,
            reranker=self.encoder(True) if rerank else None,
            keywords=keywords,
            rerank_query=rerank_query,
        )
        if rerank:
            with self._status_lock:
                self._semantic_state = "ready"
        return results
