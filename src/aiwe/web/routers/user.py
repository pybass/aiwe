"""The account pages: first-admin setup, sign-in, sign-out, and the user's own password."""

from fastapi import APIRouter
from fastapi.requests import Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from aiwe.core.api import Api
from aiwe.core.features.user.service import SESSION_LIFETIME
from aiwe.web.form import Form
from aiwe.web.templating import templates


def create_router(api: Api, cookie: str, public_host: str | None) -> APIRouter:
    """The router of the account pages.

    *cookie* is the name of the cookie that holds the token of the user session. *public_host* is the name a proxy serves the
    app by, over HTTPS; None = the app has none.
    """
    router = APIRouter()

    def sign_in(request: Request, username: str, password: str) -> RedirectResponse:
        """Open a session and send the browser to the projects with its cookie."""
        response = RedirectResponse("/", status_code=303)
        max_age = int(SESSION_LIFETIME.total_seconds())
        # Secure under the public name only: a local name is plain HTTP, where a browser may drop such a cookie.
        secure = request.url.hostname == public_host
        session_token = api.login(username, password)
        response.set_cookie(cookie, session_token, max_age=max_age, httponly=True, samesite="lax", secure=secure)
        return response

    @router.get("/setup", response_class=HTMLResponse)
    def setup_page(request: Request) -> Response:
        """The form that creates the first admin; the page exists only while there are no users."""
        if api.has_users():
            return RedirectResponse("/login", status_code=303)
        return templates.TemplateResponse(request, "user/setup.html")

    @router.post("/setup")
    def setup(request: Request, form: Form) -> RedirectResponse:
        """Create the first admin and sign them in."""
        username, password = form.get("username", ""), form.get("password", "")
        api.create_first_admin(username, password)
        return sign_in(request, username, password)

    @router.get("/login", response_class=HTMLResponse)
    def login_page(request: Request) -> Response:
        """The sign-in form; an app with no users goes to setup instead."""
        if not api.has_users():
            return RedirectResponse("/setup", status_code=303)
        return templates.TemplateResponse(request, "user/login.html")

    @router.post("/login")
    def login(request: Request, form: Form) -> RedirectResponse:
        """Sign in and go to the projects."""
        return sign_in(request, form.get("username", ""), form.get("password", ""))

    @router.get("/password", response_class=HTMLResponse)
    def password_page(request: Request) -> HTMLResponse:
        """The form that changes the signed-in user's own password."""
        return templates.TemplateResponse(request, "user/password.html")

    @router.post("/password")
    def password_change(request: Request, form: Form) -> RedirectResponse:
        """Change the signed-in user's password.

        The change ends every session of the user, so this browser is signed in again with the new password.
        """
        password = form.get("password", "")
        api.change_password(request.state.user, form.get("current_password", ""), password)
        return sign_in(request, request.state.user.username, password)

    @router.post("/logout")
    def logout(request: Request) -> RedirectResponse:
        """End the session and go to the sign-in page."""
        api.logout(request.cookies[cookie])
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie(cookie)
        return response

    return router
