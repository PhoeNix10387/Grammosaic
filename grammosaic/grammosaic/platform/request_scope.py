"""The first operation carries a reading of the request, never a new user grant."""

from typing import Literal, get_args

from grammosaic.platform.contracts import Model

Restriction = Literal["compute", "edit", "adopt", "report", "delegate", "external"]
Mode = Literal["read", "trial", "research", "report", "delegate"]
Product = Literal["table", "figure", "report"]
# Local suggestions are never deliverables of a continuing research delegation.
RequestProduct = Literal[Product, "report_suggestion"]


class RequestScope(Model):
    mode: Mode
    target: str
    products: list[RequestProduct]
    forbid: list[Restriction]


# Both transports carry the same small object. Keep the schema stable during a thread.
SCOPE_SCHEMA = {
    "type": "object",
    "properties": {
        "mode": {"type": "string", "enum": list(get_args(Mode))},
        "target": {"type": "string"},
        "products": {
            "type": "array", "items": {"type": "string", "enum": list(get_args(RequestProduct))},
        },
        "forbid": {
            "type": "array",
            "items": {"type": "string", "enum": list(get_args(Restriction))},
        },
    },
    "additionalProperties": False,
    "required": list(RequestScope.model_fields),
}
