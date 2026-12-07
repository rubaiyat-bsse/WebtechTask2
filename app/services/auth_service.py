import hmac
import secrets
from datetime import UTC, datetime, timedelta
from math import ceil
from uuid import UUID

from pwdlib import PasswordHash

from app.config import Config
from app.domain.user import OTPRecord, User
from app.errors import (
    Conflict,
    EmailNotVerified,
    InvalidCredentials,
    InvalidVerificationCode,
    NotFound,
    ResendTooSoon,
)
from app.repositories.auth_repository import AuthRepository, generate_id
from app.security import create_access_token
from app.services.email_service import EmailService

MAX_VERIFICATION_ATTEMPTS = 5


class AuthService:
    password_hasher = PasswordHash.recommended()
    _dummy_password_hash = password_hasher.hash(secrets.token_urlsafe(32))

    def __init__(self, repository: AuthRepository, email: EmailService, config: Config):
        self.repository = repository
        self.email = email
        self.config = config
        self.otp_ttl = timedelta(seconds=config.EMAIL_OTP_TTL_SECONDS)
        self.resend_delay = timedelta(seconds=config.EMAIL_OTP_RESEND_SECONDS)
        self.otp_key = secrets.token_bytes(32)

    def _hash_verification_code(self, user_id: UUID, code: str) -> str:
        # The key protects the short code if only its stored hash is exposed.
        payload = f"verify-email:{user_id}:{code}".encode()
        return hmac.digest(self.otp_key, payload, "sha256").hex()

    def _new_verification_code(self, user_id: UUID, previous_hash: str | None = None) -> tuple[str, OTPRecord]:
        while True:
            code = f"{secrets.randbelow(1_000_000):06d}"
            code_hash = self._hash_verification_code(user_id, code)
            if code_hash != previous_hash:
                return code, OTPRecord(
                    user_id=user_id,
                    code_hash=code_hash,
                    expires_at=datetime.now(UTC) + self.otp_ttl,
                )

    def _deliver_verification_code(self, user: User, code: str, otp: OTPRecord) -> None:
        self.email.send_verification_code(user.delivery_email, code)
        sent_at = datetime.now(UTC)
        self.repository.save_verification_otp(
            otp.model_copy(update={"sent_at": sent_at, "expires_at": sent_at + self.otp_ttl})
        )

    def register(self, name: str, email: str, password: str) -> User:
        if self.repository.find_user_by_email(email) is not None:
            raise Conflict("An account with this email already exists")

        user = User(
            id=generate_id(), name=name, email=email.strip().casefold(),
            delivery_email=email,
            password_hash=self.password_hasher.hash(password),
        )
        code, otp = self._new_verification_code(user.id)
        self.repository.add_user(user, otp)
        try:
            self._deliver_verification_code(user, code, otp)
        except Exception:
            self.repository.discard_registration(user.id)
            raise
        return user

    def verify_email(self, email: str, code: str) -> None:
        message = "Verification code is invalid or expired."
        with self.repository.lock:
            user = self.repository.find_user_by_email(email)
            if user is None or user.is_verified:
                raise InvalidVerificationCode(message)

            otp = self.repository.find_verification_otp(user.id)
            if (otp is None or otp.sent_at is None or otp.expires_at <= datetime.now(UTC)
                    or otp.failed_attempts >= MAX_VERIFICATION_ATTEMPTS):
                raise InvalidVerificationCode(message)

            if not hmac.compare_digest(otp.code_hash, self._hash_verification_code(user.id, code)):
                self.repository.save_verification_otp(
                    otp.model_copy(update={"failed_attempts": otp.failed_attempts + 1})
                )
                raise InvalidVerificationCode(message)

            self.repository.update_user(user.model_copy(update={"is_verified": True}))
            self.repository.remove_verification_otp(user.id)

    def resend_verification(self, email: str) -> None:
        with self.repository.lock:
            user = self.repository.find_user_by_email(email)
            if user is None:
                raise NotFound("Account does not exist.")
            if user.is_verified:
                raise Conflict("Email is already verified.")

            previous = self.repository.find_verification_otp(user.id)
            previous_hash = None
            if previous is not None:
                if previous.sent_at is None:
                    raise ResendTooSoon(1)
                seconds_left = (previous.sent_at + self.resend_delay - datetime.now(UTC)).total_seconds()
                if seconds_left > 0:
                    raise ResendTooSoon(ceil(seconds_left))
                previous_hash = previous.code_hash

            # Reserve the slot before sending so concurrent requests cannot issue two codes.
            code, otp = self._new_verification_code(user.id, previous_hash)
            self.repository.save_verification_otp(otp)

        try:
            self._deliver_verification_code(user, code, otp)
        except Exception:
            if previous is None:
                self.repository.remove_verification_otp(user.id)
            else:
                self.repository.save_verification_otp(previous)
            raise

    def login(self, email: str, password: str) -> str:
        user = self.repository.find_user_by_email(email)
        if user is None:
            password_hash = self._dummy_password_hash
        else:
            password_hash = user.password_hash

        password_matches = self.password_hasher.verify(password, password_hash)
        if user is None or not password_matches:
            raise InvalidCredentials("Invalid email or password.")
        if not user.is_verified:
            raise EmailNotVerified("Verify your email before logging in.")
        return create_access_token(self.config, user.id, user.token_version)
