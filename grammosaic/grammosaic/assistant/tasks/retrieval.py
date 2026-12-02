"""Explicit, lazy Qwen services over the selected releases; keyword paths stay independent."""

import json
import logging
import sqlite3
import threading
import time
from pathlib import Path

from research_literature.errors import SemanticRetrievalUnavailable
from research_literature.search.profile import PROFILE as LITERATURE_PROFILE

from grammosaic.assistant.variables.index import TEXT_POLICY, VariableIndex, sha256
from grammosaic.assistant.variables.retrieval_profile import VARIABLE_PROFILE
from grammosaic.assistant.variables.search import VariableSearch
from grammosaic.config import variable_search_root

logger = logging.getLogger(__name__)


class Retrieval:
    def __init__(self, config, *, catalog=None):
        self.config = config
        self.catalog = catalog
        self.root = variable_search_root(config)
        self.manifest = None
        self._index = self._encoder = self._reranker = self._literature_encoder = None
        self._status_lock = threading.Lock()
        self._manifest_lock = threading.Lock()
        self._load_lock = threading.RLock()
        self._state = "idle"
        self._stage = "尚未加载检索资源"
        self._started = self._finished = None
        self._error = None
        self._keyword_state = self._semantic_state = "not_checked"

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

    def _report(self, stage):
        with self._status_lock:
            self._stage = stage
        logger.info("Retrieval warmup: %s", stage)

    def warmup(self):
        """Prepare keyword cache and load installed semantic resources, never vectorize."""
        with self._load_lock:
            if self.status()["state"] == "ready":
                return
            with self._status_lock:
                self._state = "loading"
                self._stage = "核查现有变量索引"
                self._started = time.monotonic()
                self._finished = None
                self._error = None
            logger.info("Retrieval warmup: 核查现有变量索引")
            try:
                self._foundation_lexical()
                try:
                    self.check()
                except (OSError, ValueError, KeyError, sqlite3.Error):
                    with self._status_lock:
                        self._state = "ready"
                        self._semantic_state = "unavailable"
                        self._stage = "关键词检索已就绪；兼容的语义索引尚未安装"
                        self._finished = time.monotonic()
                    return
                self.encoder()
                self.encoder(True)
                self._report("读取并核验现有变量索引")
                if self._index is None:
                    self._index = VariableIndex(self.manifest_path.parent)
            except SemanticRetrievalUnavailable:
                with self._status_lock:
                    self._state = "ready"
                    self._semantic_state = "unavailable"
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
        if sha256(self.lexical_path) != self.manifest["lexical_sha256"]:
            raise ValueError("Variable lexical index changed")
        self._check_catalogue(self.lexical_path)

    def _check_catalogue(self, path):
        if self.catalog is None:
            from grammosaic.data.variables.catalog import FoundationCatalog

            self.catalog = FoundationCatalog(self.config.research_data_root)
        self.catalog.check()
        with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as db:
            row = db.execute(
                "SELECT value FROM metadata WHERE key='catalog_fingerprint'"
            ).fetchone()
        if row is None or row[0] != self.catalog.fingerprint:
            raise ValueError("Search index belongs to different source definitions; rebuild it")

    def _foundation_lexical(self):
        from grammosaic.assistant.variables.search import (
            build_foundation_lexical,
            foundation_lexical_path,
        )
        from grammosaic.data.variables.catalog import FoundationCatalog

        with self._manifest_lock:
            if self.catalog is None:
                self.catalog = FoundationCatalog(self.config.research_data_root)
            path = foundation_lexical_path(self.root, self.catalog)
            if not path.exists():
                build_foundation_lexical(self.catalog, path)
            self._check_catalogue(path)
        with self._status_lock:
            self._keyword_state = "ready"
        return path

    def lexical(self, query, limit, *, scope="definitions"):
        path = self._foundation_lexical()
        return VariableSearch(path).lexical(query, limit, scope=scope)

    def _load_encoder(self, attribute, profile, *, reranker=False):
        from research_literature.search.qwen import QwenEncoder

        with self._load_lock:
            model = getattr(self, attribute)
            if model is None:
                label = "重排模型" if reranker else "语义模型"
                model = QwenEncoder(
                    self.config.models_root,
                    reranker=reranker,
                    profile=profile,
                    on_stage=lambda stage: self._report(f"{label}：{stage}"),
                )
                setattr(self, attribute, model)
            return model

    def encoder(self, reranker=False):
        return self._load_encoder(
            "_reranker" if reranker else "_encoder", VARIABLE_PROFILE, reranker=reranker
        )

    def literature_vector(self, query):
        # Ranking weights and per-query instructions do not affect the embedding instance.
        ignored = {"id", "instruction", "reranker"}

        def embedding_settings(profile):
            return {k: v for k, v in profile.items() if k not in ignored}

        if embedding_settings(LITERATURE_PROFILE) == embedding_settings(VARIABLE_PROFILE):
            model = self.encoder()
        else:
            model = self._load_encoder("_literature_encoder", LITERATURE_PROFILE)
        return model.encode(query, instruction=LITERATURE_PROFILE["instruction"])

    def semantic(self, query, limit, rerank, *, keywords=None, rerank_query=None):
        if self.status()["state"] == "failed":
            raise RuntimeError("Retrieval resource initialization failed; inspect service logs")
        self.check()
        if self._index is None:
            self._index = VariableIndex(self.manifest_path.parent)
        return self._index.search(
            query,
            self.encoder(),
            limit=limit,
            reranker=self.encoder(True) if rerank else None,
            keywords=keywords,
            rerank_query=rerank_query,
        )
