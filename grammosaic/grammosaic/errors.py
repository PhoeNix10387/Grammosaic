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
