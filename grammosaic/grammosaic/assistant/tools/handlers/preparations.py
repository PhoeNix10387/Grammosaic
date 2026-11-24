"""Read the owned frozen preparation named by the submitted task view."""

from grammosaic.app.preparations.contracts import DataAssetStatus
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.platform.contracts import Model


class AssetStatusOutput(Model):
    value: DataAssetStatus


class PreparationTools:
    def data_assets(self, ctx, _):
        preparations = self.preparations or getattr(
            getattr(self.service, "frozen_reviews", None), "preparations", None
        )
        if preparations is None or preparations.assets is None:
            raise ToolFailure("service_unavailable", "Current source collection reader unavailable")
        # The same installed-resource metadata the HTTP source chooser reads. No
        # preparation, adoption, rebuild or forced retry is requested by this tool.
        return {"value": preparations.assets.status()}
