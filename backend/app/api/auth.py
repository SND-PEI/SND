
from fastapi import APIRouter, status
from app.api.utils import not_implemented
from app.schemas.auth import RegisterRequest, LoginRequest, UserResponse, TokenResponse

router = APIRouter(
    prefix="/auth",
    tags=["Authentication"],
    responses={501: {"description": "Not implemented yet"}}
)


@router.post(
    "/register",
    status_code=status.HTTP_201_CREATED,
    response_model=UserResponse,
    description="UC01; FR01. Currently returns 501; registration is not implemented.",
    summary="Register a new user"
)
async def register(data: RegisterRequest):
    # TODO: return await auth_service.register_user(...)
    not_implemented()


@router.post(
    "/login",
    status_code=status.HTTP_200_OK,
    response_model=TokenResponse,
    description="UC02; FR02. Currently returns 501; authentication is not implemented.",
    summary="Authenticate a user"
)
async def login(data: LoginRequest):
    # TODO: return await auth_service.login_user(...)
    not_implemented()


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    description="UC03; FR03. Logout mechanism is unspecified. Currently returns 501.",
    summary="Log out the current user"
)
async def logout():
    # TODO: return await auth_service.logout_user(...)
    not_implemented()
