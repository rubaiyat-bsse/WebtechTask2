import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from pwdlib import PasswordHash

from app.domain.user import User
from app.errors import Conflict
from app.errors import NotFound, ValidationFailed


@dataclass
class VerificationOTP:
    user_id: int
    purpose: str
    code_digest: str
    expires_at: datetime
    attempts: int = 0
    used: bool = False
    created_at: datetime = datetime.min.replace(tzinfo=timezone.utc)


@dataclass
class PasswordResetOTP:
    user_id: int
    code_digest: str
    expires_at: datetime
    attempts: int = 0
    used: bool = False
    created_at: datetime = datetime.min.replace(tzinfo=timezone.utc)


class AuthService:
    def __init__(self, users, store, email_service, password_hash=None):
        self.users = users
        self.store = store
        self.password_hash = password_hash or PasswordHash.recommended()
        self.email_service = email_service

    def _issue_verification(self, user):
        now = datetime.now(timezone.utc)
        recent = [o for o in self.store.verification_otps if o.user_id == user.id and
                  o.purpose == "email_verification" and now - o.created_at < timedelta(minutes=1)]
        if recent:
            raise Conflict("Please wait before requesting another verification code")
        for otp in self.store.verification_otps:
            if otp.user_id == user.id and otp.purpose == "email_verification" and not otp.used:
                otp.used = True
        code = f"{secrets.randbelow(1_000_000):06d}"
        self.store.verification_otps.append(VerificationOTP(
            user.id, "email_verification", hashlib.sha256(code.encode()).hexdigest(),
            now + timedelta(minutes=5), created_at=now,
        ))
        try:
            self.email_service.send_verification(user.email, code)
        except Exception as exc:
            raise Conflict("Verification email could not be sent; please try again later") from exc

    def register(self, name: str, email: str, password: str):
        email = email.strip().lower()
        if self.users.get_by_email(email):
            raise Conflict("A user with this email already exists")
        user = self.users.add(User(0, name.strip(), email, self.password_hash.hash(password)))
        try:
            self._issue_verification(user)
        except Exception:
            self.store.users.remove(user)
            raise
        return user

    def verify_email(self, email: str, code: str):
        user = self.users.get_by_email(email.strip().lower())
        if user is None:
            raise NotFound("User does not exist")
        otp = next((o for o in reversed(self.store.verification_otps)
                    if o.user_id == user.id and o.purpose == "email_verification"), None)
        if otp is None or otp.used or otp.expires_at <= datetime.now(timezone.utc):
            raise ValidationFailed("Verification code is invalid or expired")
        if otp.attempts >= 5:
            otp.used = True
            raise ValidationFailed("Verification attempt limit exceeded")
        otp.attempts += 1
        if not hmac.compare_digest(otp.code_digest, hashlib.sha256(code.encode()).hexdigest()):
            if otp.attempts >= 5: otp.used = True
            raise ValidationFailed("Verification code is invalid or expired")
        otp.used = True
        user.is_verified = True
        return user

    def resend_verification(self, email: str):
        user = self.users.get_by_email(email.strip().lower())
        if user is None: raise NotFound("User does not exist")
        if user.is_verified: raise Conflict("Email is already verified")
        self._issue_verification(user)
        return {"message": "A new verification code has been sent"}

    def change_password(self, user, current_password: str, new_password: str):
        if not self.password_hash.verify(current_password, user.password_hash):
            raise ValidationFailed("Current password is incorrect")
        user.password_hash = self.password_hash.hash(new_password)
        self._invalidate_tokens(user.id)

    def _invalidate_tokens(self, user_id: int):
        for token in self.store.refresh_tokens + self.store.access_tokens:
            if getattr(token, "user_id", None) == user_id:
                token.revoked = True
                if hasattr(token, "refresh_revoked"):
                    token.refresh_revoked = True

    def forgot_password(self, email: str):
        user = self.users.get_by_email(email.strip().lower())
        # Always return the same result. Do not send OTP for unknown accounts.
        if user is None:
            return {"message": "If the account exists, a password reset code has been sent"}
        now = datetime.now(timezone.utc)
        recent = [o for o in self.store.password_reset_otps
                  if o.user_id == user.id and now - o.created_at < timedelta(minutes=1)]
        if not recent:
            for otp in self.store.password_reset_otps:
                if otp.user_id == user.id and not otp.used:
                    otp.used = True
            code = f"{secrets.randbelow(1_000_000):06d}"
            otp = PasswordResetOTP(user.id, hashlib.sha256(code.encode()).hexdigest(),
                                   now + timedelta(minutes=5), created_at=now)
            self.store.password_reset_otps.append(otp)
            try:
                self.email_service.send_verification(user.email, code)
            except Exception:
                otp.used = True
                # Keep the public response identical on mail failures.
        return {"message": "If the account exists, a password reset code has been sent"}

    def reset_password(self, email: str, code: str, new_password: str):
        user = self.users.get_by_email(email.strip().lower())
        otp = next((item for item in reversed(self.store.password_reset_otps)
                    if user is not None and item.user_id == user.id), None)
        if (otp is None or otp.used or otp.expires_at <= datetime.now(timezone.utc)
                or otp.attempts >= 5):
            raise ValidationFailed("Password reset code is invalid or expired")
        otp.attempts += 1
        if not hmac.compare_digest(otp.code_digest, hashlib.sha256(code.encode()).hexdigest()):
            if otp.attempts >= 5:
                otp.used = True
            raise ValidationFailed("Password reset code is invalid or expired")
        otp.used = True
        user.password_hash = self.password_hash.hash(new_password)
        self._invalidate_tokens(user.id)
        return user
