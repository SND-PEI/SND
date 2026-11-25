from datetime import datetime, timedelta, timezone
import secrets
from typing import Annotated

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, InvalidHashError
from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import select, delete, func
from starlette.concurrency import run_in_threadpool

from app.api.dependencies import DB, CurrentUser, bearer, token_hash
from app.models.auth_session import AuthSession
from app.models.user import User
from app.schemas.auth import RegisterRequest, LoginRequest, UserResponse, TokenResponse

router = APIRouter(prefix="/auth", tags=["Authentication"])
hasher = PasswordHasher()  # Argon2id
_dummy_hash = hasher.hash(secrets.token_urlsafe(32))


def user_response(user):
    return {"id": str(user.id), "email": user.email}


@router.post("/register", status_code=201, response_model=UserResponse, summary="Register a new user", description="Create an account with an Argon2id password hash.")
async def register(data: RegisterRequest, db: DB):
    email = str(data.email).lower()
    if await db.scalar(select(User.id).where(func.lower(User.email) == email)):
        raise HTTPException(409, "Email already registered")
    user = User(email=email, password_hash=await run_in_threadpool(hasher.hash, data.password), role="user")
    db.add(user)
    await db.flush()
    return user_response(user)


@router.post("/login", response_model=TokenResponse, summary="Authenticate a user", description="Return a revocable bearer token valid for 24 hours.")
async def login(data: LoginRequest, db: DB):
    user = await db.scalar(select(User).where(func.lower(User.email) == str(data.email).lower()))
    try:
        await run_in_threadpool(hasher.verify, user.password_hash if user else _dummy_hash, data.password)
    except (VerificationError, InvalidHashError):
        raise HTTPException(401, "Invalid email or password") from None
    if user is None:
        raise HTTPException(401, "Invalid email or password")
    token = secrets.token_urlsafe(32)
    db.add(AuthSession(token_hash=token_hash(token), user_id=user.id,
                       expires_at=datetime.now(timezone.utc) + timedelta(hours=24)))
    await db.flush()
    return TokenResponse(access_token=token)


@router.post("/logout", status_code=204, summary="Log out the current user", description="Revoke the bearer token used for this request.")
async def logout(db: DB, user: CurrentUser,
                 credentials: Annotated[HTTPAuthorizationCredentials, Depends(bearer)]):
    await db.execute(delete(AuthSession).where(AuthSession.token_hash == token_hash(credentials.credentials)))
    return Response(status_code=204)
