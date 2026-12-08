"""Process-local list storage. Repositories isolate services from storage details."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class MemoryStore:
    users: list[Any] = field(default_factory=list)
    tasks: list[Any] = field(default_factory=list)
    verification_otps: list[Any] = field(default_factory=list)
    password_reset_otps: list[Any] = field(default_factory=list)
    oauth_clients: list[Any] = field(default_factory=list)
    authorization_codes: list[Any] = field(default_factory=list)
    access_tokens: list[Any] = field(default_factory=list)
    refresh_tokens: list[Any] = field(default_factory=list)


class UserRepository:
    def __init__(self, store: MemoryStore):
        self.store = store

    def get_by_email(self, email: str):
        return next((user for user in self.store.users if user.email == email), None)

    def get(self, user_id: int):
        return next((user for user in self.store.users if user.id == user_id), None)

    def add(self, user):
        user.id = max((item.id for item in self.store.users), default=0) + 1
        self.store.users.append(user)
        return user
