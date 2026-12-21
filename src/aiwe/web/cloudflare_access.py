import jwt
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import PlainTextResponse
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

from aiwe.core.config import CloudflareAccess


class RequireCloudflareAccess:
    """Refuses a request under the public host that did not pass Cloudflare Access, the sign-in in front of the app.

    Access puts a token it signed in the `Cf-Access-Jwt-Assertion` header of every request it lets through. A request
    under the public host without a live token for this application is a 403, so a mistake in the setup of Cloudflare
    does not open the app. A request under a local name is not checked: it comes from the server itself.

    Refuses also while the signing keys of Cloudflare cannot be downloaded. A plain ASGI class, as `KeepImagesLocal`.
    """

    def __init__(self, app: ASGIApp, public_host: str, access: CloudflareAccess) -> None:
        self._app = app
        self._public_host = public_host
        self._access = access
        # Keeps the keys for 5 minutes, and asks for them again at once for a token signed with a key it lacks.
        self._keys = jwt.PyJWKClient(f"https://{access.team_domain}/cdn-cgi/access/certs", timeout=5)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in {"http", "websocket"}:
            headers = Headers(scope=scope)
            if headers.get("host", "").split(":")[0] == self._public_host:
                try:
                    # In a thread: the check may download the signing keys.
                    await run_in_threadpool(self._check, headers.get("cf-access-jwt-assertion", ""))
                except jwt.PyJWTError:
                    await PlainTextResponse("no valid Cloudflare Access token", status_code=403)(scope, receive, send)
                    return
        await self._app(scope, receive, send)

    def _check(self, token: str) -> None:
        """Pass a live token that Cloudflare Access signed for this application; `jwt.PyJWTError` for any other."""
        jwt.decode(
            token,
            self._keys.get_signing_key_from_jwt(token),
            algorithms=["RS256"],
            audience=self._access.audience,
            issuer=f"https://{self._access.team_domain}",
            options={"require": ["exp"]},  # a token with no `exp` would otherwise never run out
            leeway=30,  # the clock of the server may run behind Cloudflare's, and a token from the future is refused
        )
