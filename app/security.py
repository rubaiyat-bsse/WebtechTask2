from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

import jwt

from app.config import Config


@dataclass(frozen=True)
class AccessTokenClaims:
    user_id: UUID
    token_version: int


def create_access_token(config: Config, user_id: UUID, token_version: int) -> str:
    issued_at = int(datetime.now(UTC).timestamp())
    return jwt.encode(
        {
            "sub": str(user_id),
            "exp": issued_at + config.JWT_ACCESS_TTL_SECONDS,
            "iat": issued_at,
            "iss": config.JWT_ISSUER,
            "token_version": token_version,
        },
        config.JWT_SECRET,
        algorithm=config.JWT_ALGORITHM,
    )


def verify_access_token(config: Config, token: str) -> AccessTokenClaims:
    try:
        claims = jwt.decode(
            token,
            config.JWT_SECRET,
            algorithms=[config.JWT_ALGORITHM],
            issuer=config.JWT_ISSUER,
            options={"require": ["sub", "exp", "iat", "iss", "token_version"]},
        )
        if type(claims["exp"]) is not int or type(claims["iat"]) is not int:
            raise jwt.InvalidTokenError("Invalid access token timestamps")
        if claims["exp"] <= claims["iat"]:
            raise jwt.InvalidTokenError("Invalid access token lifetime")
        token_version = claims["token_version"]
        if type(token_version) is not int or token_version < 1:
            raise jwt.InvalidTokenError("Invalid access token version")
        return AccessTokenClaims(UUID(claims["sub"]), token_version)
    except (TypeError, OverflowError, ValueError) as exc:
        raise jwt.InvalidTokenError("Invalid access token claims") from exc
