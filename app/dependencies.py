from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi import HTTPException
import secrets

from app.services.book_service import BookService
from app.services.member_service import MemberService
from app.services.auth_service import AuthService

bearer_scheme = HTTPBearer(auto_error=False)


def get_book_service(request: Request) -> BookService:
    return request.app.state.book_service


def get_member_service(request: Request) -> MemberService:
    return request.app.state.member_service


def get_auth_service(request: Request) -> AuthService:
    return request.app.state.auth_service


def get_current_user(request: Request,
                     credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme)):
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(401, "Bearer access token required", headers={"WWW-Authenticate": "Bearer"})
    token = next((item for item in request.app.state.memory_store.access_tokens
                  if secrets.compare_digest(item.access_token, credentials.credentials)), None)
    if token is None or token.revoked or token.is_expired():
        raise HTTPException(401, "Invalid or expired access token", headers={"WWW-Authenticate": "Bearer"})
    user = request.app.state.memory_store and request.app.state.user_repository.get(token.user_id)
    if user is None:
        raise HTTPException(401, "Invalid access token", headers={"WWW-Authenticate": "Bearer"})
    return user


BookServiceDependency = Annotated[BookService, Depends(get_book_service)]
MemberServiceDependency = Annotated[MemberService, Depends(get_member_service)]
AuthServiceDependency = Annotated[AuthService, Depends(get_auth_service)]
CurrentUserDependency = Annotated[object, Depends(get_current_user)]
