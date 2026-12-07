from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import InvalidTokenError

from app.domain.user import User
from app.errors import InvalidAccessToken
from app.security import verify_access_token
from app.services.auth_service import AuthService
from app.services.book_service import BookService
from app.services.member_service import MemberService
from app.services.task_service import TaskService


def get_book_service(request: Request) -> BookService:
    return request.app.state.book_service


def get_member_service(request: Request) -> MemberService:
    return request.app.state.member_service


def get_auth_service(request: Request) -> AuthService:
    return request.app.state.auth_service


def get_task_service(request: Request) -> TaskService:
    return request.app.state.task_service


BookServiceDependency = Annotated[BookService, Depends(get_book_service)]
MemberServiceDependency = Annotated[MemberService, Depends(get_member_service)]
AuthServiceDependency = Annotated[AuthService, Depends(get_auth_service)]
TaskServiceDependency = Annotated[TaskService, Depends(get_task_service)]

bearer_scheme = HTTPBearer(auto_error=False, bearerFormat="JWT")


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    auth: AuthServiceDependency,
) -> User:
    if credentials is None:
        raise InvalidAccessToken()
    try:
        claims = verify_access_token(auth.config, credentials.credentials)
    except InvalidTokenError:
        raise InvalidAccessToken() from None

    user = auth.repository.find_user_by_id(claims.user_id)
    if user is None or not user.is_verified or user.token_version != claims.token_version:
        raise InvalidAccessToken()
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]
