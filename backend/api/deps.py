"""
Rational Alpha — FastAPI Dependency Injection

Provides: database session, current authenticated user.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_db
from core.security import decode_token

bearer_scheme = HTTPBearer()


# ── DB Session ─────────────────────────────────────────────────────────────────
DbDep = Annotated[AsyncSession, Depends(get_db)]


# ── Auth ───────────────────────────────────────────────────────────────────────
async def get_current_user(
    db: DbDep,
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(bearer_scheme)],
) -> dict:
    """Decode JWT and return the authenticated user dict."""
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = decode_token(credentials.credentials)
        user_id: str = payload.get("sub")
        if user_id is None:
            raise credentials_exception
    except JWTError:
        raise credentials_exception

    result = await db.execute(
        text("SELECT id, email, display_name, initial_capital, is_active FROM users WHERE id = :id"),
        {"id": user_id},
    )
    row = result.fetchone()
    if row is None or not row[4]:
        raise credentials_exception

    return {
        "id": uuid.UUID(str(row[0])),
        "email": row[1],
        "display_name": row[2],
        "initial_capital": float(row[3]),
    }


CurrentUser = Annotated[dict, Depends(get_current_user)]
