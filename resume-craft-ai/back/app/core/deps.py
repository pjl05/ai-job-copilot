"""FastAPI dependencies: DB session, Redis, current user, admin."""
from typing import Annotated

from fastapi import Depends, Header
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ForbiddenError, UnauthorizedError
from app.core.security import decode_token
from app.db.redis import get_redis as _get_redis
from app.db.session import get_db as _get_db
from app.models import User

DbSession = Annotated[AsyncSession, Depends(_get_db)]
RedisDep = Annotated[_get_redis().__class__, Depends(lambda: _get_redis())]


async def get_current_user(
    db: DbSession,
    authorization: Annotated[str | None, Header()] = None,
) -> User:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise UnauthorizedError("missing bearer token")
    token = authorization.split(" ", 1)[1].strip()
    try:
        payload = decode_token(token)
    except ValueError as e:
        raise UnauthorizedError(str(e)) from e

    user_id = payload.get("sub")
    if not user_id:
        raise UnauthorizedError("invalid token payload")

    user = await db.get(User, user_id)
    if user is None or not user.is_active:
        raise UnauthorizedError("user not found or disabled")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


async def get_current_admin(
    current_user: CurrentUser,
) -> User:
    if not current_user.is_admin:
        raise ForbiddenError("admin access required")
    return current_user


CurrentAdmin = Annotated[User, Depends(get_current_admin)]
