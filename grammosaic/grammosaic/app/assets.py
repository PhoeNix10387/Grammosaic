"""Lazy installation-bound public assets. No model, account, or scientific recomputation."""

import logging
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Annotated, Literal

from pydantic import Field

from grammosaic.platform.contracts import Model


class Collection(Model):
    id: str
    name: str


class DataAssetStatus(Model):
    available: bool
    state: Literal["loading", "ready", "failed"]
    asset_version: str | None = None
    asset_id: str | None = None
    collections: list[Collection] = Field(default_factory=list)
    error: str | None = None


class DataAssets:
    def __init__(self, foundation):
        self.foundation = foundation
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="data-activation")
        self._activation = None

    def foundation_status(self):
        """Verify the public release and enumerate its actual D-PLACE collections."""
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
        }

    def warmup(self, *, retry=False):
        """Verify installed foundation files without producing or rebuilding data."""
        with self._lock:
            if self._activation is None or (retry and self._activation.done()):
                self._activation = self._pool.submit(self.foundation_status)
            return self._activation

    def prewarm_classification(self):
        """Prime the first shared sample read after activation, without gating data availability."""
        activation = self.warmup()

        def load():
            if activation.cancelled() or activation.exception() is not None:
                return
            try:
                self.foundation.check()
                return self.foundation.connections.classification_content_id
            except (OSError, ValueError, KeyError, sqlite3.Error):
                logging.getLogger(__name__).warning(
                    "Classification warmup failed. A direct read will retry.", exc_info=True
                )

        return self._pool.submit(load)

    def status(self, *, retry=False):
        future = self.warmup(retry=retry)
        if not future.done():
            return {"available": False, "state": "loading", "collections": []}
        try:
            result = future.result()
            self.foundation.check()
            return result
        except (OSError, ValueError, KeyError, sqlite3.Error):
            return {
                "available": False,
                "state": "failed",
                "error": "无法核实已安装的数据版本，请检查数据文件与来源索引。",
                "collections": [],
            }

    def close(self):
        self._pool.shutdown(wait=True, cancel_futures=True)


def install_routes(app, assets, user):
    from fastapi import Depends

    @app.get("/api/data-assets", response_model=DataAssetStatus)
    def status(current: Annotated[object, Depends(user)], retry: bool = False):
        return assets.status(retry=retry)
