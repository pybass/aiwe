"""The web app: its routes, the checks before each, the headers it adds, and core's errors as HTTP codes."""

from pathlib import Path
from typing import override

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.requests import Request
from fastapi.responses import PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from aiwe.core.api import Api
from aiwe.core.config import Config
from aiwe.core.errors import ForbiddenError, InvalidOperationError, NotFoundError, UnauthorizedError
from aiwe.web.cloudflare_access import RequireCloudflareAccess
from aiwe.web.routers import admin, agent_api, chat, chat_list, dictation, file, project, side_chat, taskwe_api, upload, user


class CheckedStaticFiles(StaticFiles):
    """Static files that a browser checks with the server before every use."""

    @override
    async def get_response(self, path: str, scope: Scope) -> Response:
        """The static file at *path*, with the header that makes a browser ask before it uses its copy."""
        response = await super().get_response(path, scope)
        # Without it a browser guesses how long a file stays fresh and may show an edited file hours late.
        response.headers["Cache-Control"] = "no-cache"
        return response


class KeepImagesLocal:
    """Lets a page load images only from the app.

    A tricked agent could put the user's data in the address of an image on another site, and the browser would send
    it there. A raw file keeps the policy it has.

    A plain ASGI class, not `@app.middleware("http")`: that one hides from a route that its client has left, and
    `/api/ask` must see it.
    """

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def send_with_policy(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                if headers.get("content-type", "").startswith("text/html"):
                    headers.setdefault("Content-Security-Policy", "img-src 'self'")
            await send(message)

        await self._app(scope, receive, send_with_policy)


def create_app(api: Api, port: int, config: Config) -> FastAPI:
    """The web app over *api*, for a server on *port* of 127.0.0.1; the port names the session cookie.

    The public host of *config* is the name a proxy in front serves the app by, over HTTPS; with none, the app
    answers only under its local names.
    """
    public_host = config.public_host
    # Named by the port: a browser keeps one cookie jar per host, whatever the port, so two apps on 127.0.0.1, such as
    # the dev app and the real one, would overwrite each other's session.
    cookie = f"aiwe_{port}"

    def is_for_program(request: Request) -> bool:
        """Whether the path is for a program, not a browser: an agent or taskwe, which a token of its own lets in.

        Such a request comes with no `Origin` and no cookie. Each route there hands its token to `Api`, which checks it.
        """
        return request.url.path in {"/api/ask", "/api/title"} or request.url.path.startswith("/api/taskwe/")

    def require_own_page(request: Request) -> None:
        """Refuse a write that no page of the app sent: its `Origin` must be the address the request came by.

        A browser sends `Origin` with every write, so a write without one is refused too.
        """
        if request.method in {"GET", "HEAD"} or is_for_program(request):
            return
        # The public name is always HTTPS and a local one plain HTTP: the app itself listens only on 127.0.0.1.
        scheme = "https" if request.url.hostname == public_host else "http"
        if request.headers.get("origin") != f"{scheme}://{request.headers['host']}":
            raise HTTPException(status_code=403, detail="a write must come from a page of the app")

    def require_user(request: Request) -> None:
        """Put the signed-in user in `request.state.user`; only the sign-in and setup pages open without one."""
        request.state.user = None
        if request.url.path in {"/login", "/setup"} or is_for_program(request):
            return
        try:
            request.state.user = api.authenticate(request.cookies.get(cookie, ""))
        except UnauthorizedError as e:
            # A fetch by htmx follows a redirect, and would swap the sign-in page into the part it asked for.
            if "HX-Request" in request.headers:
                raise HTTPException(status_code=401) from e
            # An exception is the only way a dependency can answer the request itself; the Location header makes it
            # a redirect.
            raise HTTPException(status_code=303, headers={"Location": "/login"}) from e

    # App-wide dependencies, so a route added later is closed to strangers and to other sites by default.
    app = FastAPI(title="aiwe", dependencies=[Depends(require_own_page), Depends(require_user)])
    # A middleware, not a dependency: `/static` is outside the dependencies. Added first, so it runs after the check
    # of the host name below.
    if public_host is not None and config.cloudflare_access is not None:
        app.add_middleware(RequireCloudflareAccess, public_host=public_host, access=config.cloudflare_access)
    # Without it a page of any site could read the app: it points its own host name at 127.0.0.1 (DNS rebinding).
    hosts = ["127.0.0.1", "localhost"] if public_host is None else ["127.0.0.1", "localhost", public_host]
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)

    app.add_middleware(KeepImagesLocal)

    # A mount is outside the app-wide dependency: the sign-in page needs the styles before anyone signs in.
    app.mount("/static", CheckedStaticFiles(directory=Path(__file__).parent / "static"))
    app.include_router(user.create_router(api, cookie, public_host))
    app.include_router(admin.create_router(api))
    app.include_router(project.create_router(api))
    app.include_router(chat_list.create_router(api))
    app.include_router(chat.create_router(api))
    app.include_router(side_chat.create_router(api))
    app.include_router(dictation.create_router(api))
    app.include_router(file.create_router(api))
    app.include_router(upload.create_router(api))
    app.include_router(agent_api.create_router(api))
    app.include_router(taskwe_api.create_router(api))

    @app.exception_handler(ForbiddenError)
    def forbidden(_request: Request, exc: Exception) -> PlainTextResponse:
        return PlainTextResponse(str(exc), status_code=403)

    @app.exception_handler(NotFoundError)
    def not_found(_request: Request, exc: Exception) -> PlainTextResponse:
        return PlainTextResponse(str(exc), status_code=404)

    @app.exception_handler(InvalidOperationError)
    def invalid(_request: Request, exc: Exception) -> PlainTextResponse:
        return PlainTextResponse(str(exc), status_code=400)

    return app
