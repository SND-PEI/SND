from fastapi import APIRouter, HTTPException, Response
from app.api.dependencies import DB, CurrentUser
from app.api.auth import user_response
from app.schemas.auth import UserResponse
from app.schemas.users import UpdateUserRequest

router = APIRouter(prefix="/users", tags=["Users"])


@router.get("/me", response_model=UserResponse, summary="Get current user", description="Retrieve the authenticated user's profile.")
async def get_current_user(user: CurrentUser):
    return user_response(user)


@router.patch("/me", response_model=UserResponse, summary="Update current user", description="Update the authenticated user's email. Explicit null is rejected.")
async def update_current_user(data: UpdateUserRequest, db: DB, user: CurrentUser):
    if "email" in data.model_fields_set:
        if data.email is None:
            raise HTTPException(422, "Email cannot be null")
        user.email = str(data.email).lower()
        await db.flush()
    return user_response(user)


@router.delete("/me", status_code=204, summary="Delete current user account", description="Delete an unused account. Existing history prevents deletion (409).")
async def delete_current_user(db: DB, user: CurrentUser):
    await db.delete(user)
    await db.flush()
    return Response(status_code=204)
