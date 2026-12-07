from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr, StringConstraints


class AuthEmailRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    email: EmailStr


class RegistrationRequest(AuthEmailRequest):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    # Unlike the name, the password keeps every character exactly as supplied.
    password: Annotated[SecretStr, Field(min_length=15, max_length=128)]


class RegistrationResponse(BaseModel):
    id: UUID
    name: str
    email: str
    is_verified: bool
    message: str


class VerifyEmailRequest(AuthEmailRequest):
    otp: Annotated[str, StringConstraints(pattern=r"^[0-9]{6}$")]


class LoginRequest(AuthEmailRequest):
    password: Annotated[SecretStr, Field(max_length=128)]


class MessageResponse(BaseModel):
    message: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
