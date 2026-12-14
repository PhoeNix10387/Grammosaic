from hmac import compare_digest
from typing import Annotated

from fastapi import Depends, HTTPException, Request, Response

from grammosaic.app.accounts.contracts import Credentials, RegistrationCredentials, UserOut

COOKIE = "grammosaic_session"


def install_routes(app, auth, researches, evidence, runtime, config, user):
    CurrentUser = Annotated[object, Depends(user)]

    def profile(current):
        return UserOut(id=current.id, username=current.username, web_search_available=config.web_available)

    def authenticate(body, response, register=False):
        try:
            current, token, expiry = (auth.register if register else auth.login)(
                body.username, body.password
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        response.set_cookie(
            COOKIE,
            token,
            httponly=True,
            samesite="lax",
            secure=config.environment == "production",
            expires=expiry,
            path="/",
        )
        return profile(current)

    @app.post("/api/auth/register", response_model=UserOut)
    def register(body: RegistrationCredentials, response: Response):
        expected = config.registration_invite_code
        if expected is None or not expected.get_secret_value():
            raise HTTPException(503, "暂未开放注册")
        if not compare_digest(
            body.invite_code.get_secret_value().encode(), expected.get_secret_value().encode()
        ):
            raise HTTPException(403, "邀请码不正确")
        return authenticate(body, response, True)

    @app.post("/api/auth/login", response_model=UserOut)
    def login(body: Credentials, response: Response):
        return authenticate(body, response)

    @app.get("/api/auth/me", response_model=UserOut)
    def me(current: CurrentUser):
        return profile(current)

    @app.post("/api/auth/logout", status_code=204)
    def logout(request: Request, response: Response):
        auth.logout(request.cookies.get(COOKIE))
        response.delete_cookie(COOKIE, path="/")
