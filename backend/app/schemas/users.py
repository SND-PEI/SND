from pydantic import BaseModel, EmailStr


class UpdateUserRequest(BaseModel):
    email: EmailStr | None = None
    # TODO: Define explicit-null semantics before integrating partial updates.
