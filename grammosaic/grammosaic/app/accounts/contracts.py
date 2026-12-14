from pydantic import Field, SecretStr

from grammosaic.platform.contracts import Model


class Credentials(Model):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=6, max_length=256)


class RegistrationCredentials(Credentials):
    invite_code: SecretStr = Field(min_length=1, max_length=256)


class UserOut(Model):
    id: str
    username: str
    web_search_available: bool = False
