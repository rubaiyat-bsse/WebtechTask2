from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class User(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    name: str
    email: str
    delivery_email: str
    password_hash: str = Field(repr=False)
    is_verified: bool = False
    token_version: int = Field(default=1, ge=1, strict=True)


class OTPRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    user_id: UUID
    code_hash: str = Field(repr=False)
    expires_at: datetime
    sent_at: datetime | None = None
    failed_attempts: int = 0
