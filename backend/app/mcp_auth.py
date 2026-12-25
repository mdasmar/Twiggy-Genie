from collections.abc import Iterator
from contextlib import contextmanager

from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from sqlalchemy.orm import Session
from starlette.requests import Request

from app.db import SessionLocal
from app.models import User


def get_mcp_user_id(ctx: Context) -> int:
    try:
        request = ctx.request_context.request
    except ValueError:
        raise ToolError("Authentication required.") from None

    if not isinstance(request, Request):
        raise ToolError("Authentication required.")

    user_id = getattr(request.state, "user_id", None)

    if type(user_id) is not int or user_id <= 0:
        raise ToolError("Authentication required.")

    return user_id


def get_mcp_user(db: Session, user_id: int) -> User:
    user = db.get(User, user_id)

    if user is None:
        raise ToolError("Authentication required.")

    return user


@contextmanager
def mcp_user_session(ctx: Context) -> Iterator[tuple[Session, User]]:
    user_id = get_mcp_user_id(ctx)

    with SessionLocal() as db:
        user = get_mcp_user(db, user_id)
        yield db, user
