"""HTTP entry points shared by all four services."""

import os
from secrets import compare_digest

from day28_auth import InvalidToken, verify
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest, start_http_server
from starlette.requests import Request
from starlette.responses import JSONResponse, Response


def required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing {name}")
    return value


def matches(token: str, expected: str) -> bool:
    return bool(expected) and compare_digest(token.encode(), expected.encode())


class AuthenticatedApp:
    """Keep credentials out of tool arguments, metrics and response details."""

    def __init__(self, app, *, a2a=False):
        self.app = app
        self.a2a = a2a
        self.a2a_token = required("A2A_TOKEN") if a2a else None
        if len(required("JWT_SECRET")) < 24:
            raise RuntimeError("JWT_SECRET too short")

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan" and os.getenv("PROMETHEUS_PORT"):
            # Scrape listener on the container network only. No MCP or A2A routes.
            server, worker = start_http_server(int(os.environ["PROMETHEUS_PORT"]))
            try:
                return await self.app(scope, receive, send)
            finally:
                server.shutdown()
                server.server_close()
                worker.join()
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request = Request(scope)
        path = request.url.path
        if request.method == "GET" and path == "/health":
            return await JSONResponse({"status": "ok"})(scope, receive, send)
        if (
            self.a2a
            and request.method == "GET"
            and path == "/.well-known/agent-card.json"
        ):
            return await self.app(scope, receive, send)

        headers = request.headers.getlist("authorization")
        scheme, _, token = (headers[0] if len(headers) == 1 else "").partition(" ")
        if scheme.lower() != "bearer":
            token = ""
        metrics = request.method == "GET" and path == "/metrics"
        if self.a2a:
            authenticated = matches(token, self.a2a_token)
        else:
            try:
                request.state.identity = verify(token)
                authenticated = True
            except InvalidToken:
                authenticated = False

        if not authenticated:
            response = JSONResponse(
                {"error": "Unauthorized"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
            return await response(scope, receive, send)
        if metrics:
            response = Response(
                generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST}
            )
            return await response(scope, receive, send)
        return await self.app(scope, receive, send)
