from threading import RLock
from uuid import UUID, uuid4

from app.domain.user import OTPRecord, User
from app.errors import Conflict, NotFound


def generate_id() -> UUID:
    return uuid4()


class AuthRepository:
    def __init__(self):
        self.users: list[User] = []
        self.verification_otps: list[OTPRecord] = []
        self.password_reset_otps: list[OTPRecord] = []
        # Services can hold the lock across several repository calls for one state change.
        self.lock = RLock()

    def find_user_by_email(self, email: str) -> User | None:
        normalized = email.strip().casefold()
        with self.lock:
            return next((user for user in self.users if user.email == normalized), None)

    def find_user_by_id(self, user_id: UUID) -> User | None:
        with self.lock:
            return next((user for user in self.users if user.id == user_id), None)

    def add_user(self, user: User, verification_otp: OTPRecord) -> None:
        with self.lock:
            if any(existing.email == user.email for existing in self.users):
                raise Conflict("An account with this email already exists")
            self.users.append(user)
            self.verification_otps.append(verification_otp)

    def update_user(self, user: User) -> None:
        with self.lock:
            if any(other.email == user.email and other.id != user.id for other in self.users):
                raise Conflict("An account with this email already exists")
            for index, existing in enumerate(self.users):
                if existing.id == user.id:
                    self.users[index] = user
                    return
            raise NotFound("User does not exist")

    def increment_token_version(self, user_id: UUID) -> None:
        with self.lock:
            user = self.find_user_by_id(user_id)
            if user is None:
                raise NotFound("User does not exist")
            self.update_user(user.model_copy(update={"token_version": user.token_version + 1}))

    def find_verification_otp(self, user_id: UUID) -> OTPRecord | None:
        with self.lock:
            return next((otp for otp in self.verification_otps if otp.user_id == user_id), None)

    def save_verification_otp(self, otp: OTPRecord) -> None:
        with self.lock:
            self.remove_verification_otp(otp.user_id)
            self.verification_otps.append(otp)

    def remove_verification_otp(self, user_id: UUID) -> None:
        with self.lock:
            self.verification_otps[:] = [
                otp for otp in self.verification_otps if otp.user_id != user_id
            ]

    def discard_registration(self, user_id: UUID) -> None:
        with self.lock:
            self.users[:] = [user for user in self.users if user.id != user_id]
            self.remove_verification_otp(user_id)
