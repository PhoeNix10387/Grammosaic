"""Lazy installation-bound public assets. No model, account, or scientific recomputation."""

import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from functools import cached_property

from grammosaic.app.preparations.review_contracts import ResourceCapability, ResourceReadiness
from grammosaic.data.samples.frozen_review_types import PublicIssue
from grammosaic.errors import AssetChangedError, AssetUnavailableError


class DataAssets:
    def __init__(self, config):
        self.config = config
        self._lock = threading.RLock()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="data-activation")
        self._activation = None

    @cached_property
    def foundation(self):
        from grammosaic.data.sources.foundation import FoundationData

        return FoundationData(self.config.research_data_root)

    def foundation_status(self):
        """Source readiness does not imply that research inputs have been prepared."""
        from grammosaic.data.sources.foundation import DATABASES

        for name in DATABASES:
            with self.foundation.open(name):
                pass
        profiles = self.foundation.connections.profiles()
        self.foundation.connections.provenance()
        with self.foundation.open("dplace") as reader:
            names = {r["contribution_id"]: r["name"] for r in reader.table("datasets")}
        return {
            "available": True,
            "state": "ready",
            "asset_version": "research-data-0.2",
            "asset_id": self.foundation.id,
            "collections": [
                {"id": identity, "name": names[identity]}
                for identity in sorted({p["collection_id"] for p in profiles})
            ],
            "readiness": ResourceReadiness(
                public_sources=ResourceCapability(state="ready", available=True),
                catalog=ResourceCapability(state="ready", available=True),
                model_inputs=ResourceCapability(state="not_prepared"),
            ).model_dump(mode="json"),
        }

    def warmup(self, *, retry=False):
        """Verify installed foundation files without producing or rebuilding data."""
        with self._lock:
            if retry or self._activation is None:
                self._activation = self._pool.submit(self.foundation_status)
            return self._activation

    def ready(self, expected_id=None):
        future = self.warmup()
        if not future.done():
            raise AssetUnavailableError("公共数据正在后台校验，请等待就绪后准备。")
        future.result()
        return self.require(expected_id)

    def require(self, expected_id=None):
        self.foundation.check()
        if expected_id is not None and self.foundation.id != expected_id:
            raise AssetChangedError("公共数据版本已变化，请重新查看后准备。")
        return self.foundation

    def status(self, *, retry=False):
        future = self.warmup(retry=retry)
        if not future.done():
            return {"available": False, "state": "loading", "collections": []}
        try:
            return future.result()
        except (OSError, ValueError, KeyError, sqlite3.Error) as error:
            return {
                "available": False,
                "state": "failed",
                "collections": [],
                "error": "数据基础读取失败，请检查已准备的来源与关联资料。",
                "readiness": ResourceReadiness(
                    public_sources=self._capability(error, "public_sources"),
                    catalog=self._capability(error, "catalog"),
                    model_inputs=ResourceCapability(state="not_prepared"),
                ).model_dump(mode="json"),
            }

    @staticmethod
    def _capability(error, resource):
        changed = isinstance(error, AssetChangedError)
        return ResourceCapability(
            state="changed" if changed else "unavailable",
            issues=[
                PublicIssue(
                    code="resource_changed" if changed else "resource_unavailable",
                    stage="resource_readiness",
                    category="binding",
                    message="资源验核发生变化。" if changed else "资源尚未安装。",
                    unit="resource",
                    reference=resource,
                    responsibility="host",
                )
            ],
        )

    def catalog(self, expected_id=None):
        raise AssetUnavailableError("基础属性请通过共享 connections 读取；旧研究使用其冻结目录。")

    def warmup_catalog(self, *, retry=False):
        raise AssetUnavailableError("基础属性请通过共享 connections 读取；旧研究使用其冻结目录。")

    def close(self):
        self._pool.shutdown(wait=True, cancel_futures=True)

    def area_directory(self):
        raise AssetUnavailableError("Area 请通过共享 connections 读取；旧研究使用其冻结属性。")
