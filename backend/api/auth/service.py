"""Auth service: register, login, refresh."""
import uuid
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from core.security import hash_password, verify_password, create_access_token, create_refresh_token, decode_token
from services.paper_trading import setup_initial_capital
from config import settings


async def register_user(session: AsyncSession, email: str, display_name: str, password: str) -> dict:
    existing = await session.execute(text("SELECT id FROM users WHERE email = :e"), {"e": email})
    if existing.fetchone():
        return {"error": "Email already registered"}

    user_id = uuid.uuid4()
    await session.execute(
        text(
            "INSERT INTO users (id, email, display_name, password_hash, initial_capital) "
            "VALUES (:id, :email, :dn, :ph, :ic)"
        ),
        {
            "id": str(user_id),
            "email": email,
            "dn": display_name,
            "ph": hash_password(password),
            "ic": settings.DEFAULT_VIRTUAL_CAPITAL,
        },
    )
    await setup_initial_capital(session, user_id, settings.DEFAULT_VIRTUAL_CAPITAL)
    return {"id": user_id, "email": email, "display_name": display_name,
            "initial_capital": settings.DEFAULT_VIRTUAL_CAPITAL}


async def authenticate_user(session: AsyncSession, email: str, password: str) -> dict | None:
    result = await session.execute(
        text("SELECT id, email, display_name, password_hash, initial_capital FROM users WHERE email = :e"),
        {"e": email},
    )
    row = result.fetchone()
    if row is None or not verify_password(password, row[3]):
        return None
    return {"id": str(row[0]), "email": row[1], "display_name": row[2], "initial_capital": float(row[4])}


def create_token_pair(user_id: str) -> dict:
    return {
        "access_token": create_access_token(user_id),
        "refresh_token": create_refresh_token(user_id),
        "token_type": "bearer",
    }


def refresh_tokens(refresh_token: str) -> dict | None:
    try:
        payload = decode_token(refresh_token)
        if payload.get("type") != "refresh":
            return None
        user_id = payload.get("sub")
        return create_token_pair(user_id)
    except Exception:
        return None
