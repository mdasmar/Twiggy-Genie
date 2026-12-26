import os
import re
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from mcp.server.transport_security import TransportSecuritySettings
from starlette.types import Receive, Scope, Send

from app import providers
from app.auth import bearer_scheme
from app.auth import router as auth_router
from app.cart_routes import router as cart_router
from app.chat_routes import router as chat_router
from app.discovery import UnresolvedAllergensError
from app.discovery_routes import router as discovery_router
from app.evaluation import router as eval_router
from app.mcp_server import mcp
from app.order_routes import router as order_router
from app.security import verify_access_token


HOST = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*"


def frontend_origins():
    origins = [o.strip() for o in os.getenv("FRONTEND_ORIGINS", "").split(",") if o.strip()]
    for origin in origins:
        if not re.fullmatch(rf"https://{HOST}|http://(?:localhost|127\.0\.0\.1)(?::[0-9]{{1,5}})?", origin):
            raise ValueError("Use explicit HTTPS frontend origins or local development origins")
    return origins


class ApiCors(CORSMiddleware):
    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and (
            scope["path"] == "/health" or scope["path"].startswith("/api/")
        ):
            return await super().__call__(scope, receive, send)
        return await self.app(scope, receive, send)


@asynccontextmanager
async def lifespan(app: FastAPI):
    public_host = os.getenv("MCP_PUBLIC_HOST", "").strip()
    if public_host and not re.fullmatch(HOST, public_host):
        raise ValueError("MCP_PUBLIC_HOST must be a bare hostname")
    if os.getenv("RAILWAY_ENVIRONMENT_ID"):
        if not public_host or not frontend_origins():
            raise RuntimeError("Configure MCP_PUBLIC_HOST and FRONTEND_ORIGINS")
        if not os.getenv("LLM_READINESS_JSON") or not any(providers.candidates()):
            raise RuntimeError("No verified Railway provider. Check LLM_READINESS_JSON and model settings")
    transport = None
    if public_host:
        transport = TransportSecuritySettings(
            allowed_hosts=["127.0.0.1:*", "localhost:*", "[::1]:*", public_host],
            allowed_origins=[
                "http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*",
                f"https://{public_host}",
            ],
        )
    app.state.mcp_http = mcp.streamable_http_app(
        stateless_http=True,
        json_response=True,
        transport_security=transport,
    )

    async with mcp.session_manager.run():
        yield


app = FastAPI(lifespan=lifespan)
app.add_middleware(
    ApiCors,
    allow_origins=frontend_origins(),
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(auth_router)
app.include_router(eval_router)
app.include_router(discovery_router)
app.include_router(cart_router)
app.include_router(chat_router)
app.include_router(order_router)


class MCPHandler:
    async def __call__(
        self, scope: Scope, receive: Receive, send: Send,
    ) -> None:
        request = Request(scope, receive)
        credentials = await bearer_scheme(request)

        user_id = None
        if credentials is not None:
            user_id = verify_access_token(credentials.credentials)

        if user_id is None:
            response = JSONResponse(
                status_code=401,
                content={"detail": "Invalid or missing authentication token"},
                headers={"WWW-Authenticate": "Bearer"},
            )
            await response(scope, receive, send)
            return

        request.state.user_id = user_id
        await app.state.mcp_http(scope, receive, send)


app.add_route("/mcp", MCPHandler(), include_in_schema=False)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request,
    exc: RequestValidationError,
):
    safe_errors = []

    for error in exc.errors():
        safe_errors.append({
            "type": error["type"],
            "loc": error["loc"],
            "msg": error["msg"],
        })

    return JSONResponse(
        status_code=422,
        content={"detail": safe_errors},
    )


@app.exception_handler(UnresolvedAllergensError)
async def unresolved_allergens_handler(
    request: Request,
    exc: UnresolvedAllergensError,
):
    return JSONResponse(
        status_code=422,
        content={
            "detail": {
                "code": "unresolved_allergens",
                "message": str(exc),
                "allergens": exc.unresolved,
            }
        },
    )


@app.get("/health")
def health():
    return {"status": "ok"}
