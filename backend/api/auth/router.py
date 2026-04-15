"""Auth router: /api/v1/auth/*"""
from fastapi import APIRouter, HTTPException, status
from api.auth.schemas import RegisterRequest, LoginRequest, TokenResponse, RefreshRequest, UserResponse
from api.auth import service
from api.deps import DbDep, CurrentUser

router = APIRouter()


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def register(body: RegisterRequest, db: DbDep):
    """Register a new user. Grants ₺1,000,000 in virtual capital."""
    result = await service.register_user(db, body.email, body.display_name, body.password)
    if "error" in result:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=result["error"])
    return UserResponse(
        id=str(result["id"]),
        email=result["email"],
        display_name=result["display_name"],
        initial_capital=result["initial_capital"],
    )


@router.post("/login", response_model=TokenResponse)
async def login(body: LoginRequest, db: DbDep):
    """Login with email/password. Returns JWT access + refresh tokens."""
    user = await service.authenticate_user(db, body.email, body.password)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    return service.create_token_pair(user["id"])


@router.post("/refresh", response_model=TokenResponse)
async def refresh(body: RefreshRequest):
    """Refresh access token using a valid refresh token."""
    tokens = service.refresh_tokens(body.refresh_token)
    if tokens is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token",
        )
    return tokens


@router.get("/me", response_model=UserResponse)
async def me(current_user: CurrentUser):
    """Return current authenticated user profile."""
    return UserResponse(
        id=str(current_user["id"]),
        email=current_user["email"],
        display_name=current_user["display_name"],
        initial_capital=current_user["initial_capital"],
    )
