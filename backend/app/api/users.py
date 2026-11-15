from fastapi import APIRouter, status

from app.api.utils import not_implemented
from app.schemas.auth import UserResponse
from app.schemas.users import UpdateUserRequest

router = APIRouter(
    prefix="/users",
    tags=["Users"],
    responses={501: {"description": "Not implemented yet"}},
)


@router.get(
    "/me",
    response_model=UserResponse,
    status_code=status.HTTP_200_OK,
    summary="Get current user",
    description="Retrieve the authenticated user's profile. Currently returns 501; authentication and retrieval are not implemented.",
)
async def get_current_user():
    # TODO: return await user_service.get_current_user(...)
    not_implemented()


@router.patch(
    "/me",
    response_model=UserResponse,
    status_code=status.HTTP_200_OK,
    summary="Update current user",
    description="Partially update the authenticated user's email. Password changes are outside this contract. Currently returns 501.",
)
async def update_current_user(data: UpdateUserRequest):
    # TODO: Integrate user_service using only explicitly supplied fields.
    not_implemented()


@router.delete(
    "/me",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete current user account",
    description="Request deletion of the authenticated user's account. Cascading deletion and retention policies remain unspecified. Currently returns 501.",
)
async def delete_current_user():
    # TODO: Integrate user_service after account deletion policies are defined.
    not_implemented()
