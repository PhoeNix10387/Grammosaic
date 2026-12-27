from traceback import walk_tb


def diagnostic(error):
    """Report the failure site without copying input values or exception text into shared logs."""
    location = ""
    for frame, number in walk_tb(error.__traceback__):
        module = frame.f_globals.get("__name__", "")
        if module.startswith("grammosaic."):
            location = f" at {module}.{frame.f_code.co_name}:{number}"
    return type(error).__name__ + location


class GrammosaicError(Exception):
    code = "request_failed"
    user_message = "The request could not be completed."
    status_code = 400


class InvalidCredentialsError(GrammosaicError):
    code = "invalid_credentials"
    user_message = "The username or password is incorrect."
    status_code = 401


class NotFoundError(GrammosaicError):
    code = "not_found"
    user_message = "The requested resource was not found."
    status_code = 404


class InvalidInputError(GrammosaicError):
    code = "invalid_input"
    user_message = "The request parameters are invalid."
    status_code = 400


class SocietyCollectionRequiredError(InvalidInputError):
    code = "society_collection_required"

    def __init__(self, collections):
        self.collections = collections
        super().__init__(
            "Joint description requires one unambiguous society collection. Choose "
            "society_collection_id from: " + ", ".join(item["id"] for item in collections)
        )


class ConflictError(GrammosaicError):
    code = "conflict"
    user_message = "The request conflicts with the current state."
    status_code = 409


class ResearchVersionChanged(ConflictError):
    """The new question was rejected before any task or receipt was created."""

    code = "research_version_changed"
    user_message = "研究已变化，请重新发送。"


class ResearchBusyError(ConflictError):
    code = "research_busy"
    user_message = "请先停止这项研究中仍在进行或等待答复的任务，再删除研究。"


class DeletedCreationError(GrammosaicError):
    code = "research_deleted"
    user_message = "这次创建的研究已删除。如需重新开始，请新建研究。"
    status_code = 410


class UnreadableResearchError(ConflictError):
    code = "research_unreadable"
    user_message = "在当前版本中无法打开，原资料仍保留。"


class ResearchReadInterrupted(GrammosaicError):
    code = "research_read_interrupted"
    user_message = "暂时无法读取研究，请稍后重试。"
    status_code = 503


class StaleVersionError(ConflictError):
    """An original execution or frozen binding has been invalidated."""


class AssetUnavailableError(GrammosaicError):
    code = "data_asset_unavailable"
    status_code = 503


class AssetChangedError(ConflictError):
    code = "data_asset_changed"


class UsernameTakenError(ConflictError):
    code = "username_taken"
    user_message = "This username is already taken. Choose another or sign in."


class InvalidAuthorizationError(GrammosaicError):
    code = "invalid_authorization"
    user_message = "The current request does not authorize this action."
    status_code = 403
