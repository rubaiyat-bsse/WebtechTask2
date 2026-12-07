from fastapi import APIRouter, Response

from app.auth_schemas import (
    AuthEmailRequest,
    LoginRequest,
    MessageResponse,
    RegistrationRequest,
    RegistrationResponse,
    TokenResponse,
    VerifyEmailRequest,
)
from app.dependencies import AuthServiceDependency
from app.schemas import ERROR_RESPONSES, Problem

AUTH_ERRORS = {
    status: {
        "description": description,
        "content": {"application/problem+json": {"schema": Problem.model_json_schema()}},
    }
    for status, description in (
        (400, "Invalid or expired verification code"),
        (401, "Invalid credentials"),
        (403, "Email verification required"),
        (429, "Verification resend cooldown"),
        (503, "Email delivery unavailable"),
    )
}
AUTH_ERRORS[429]["headers"] = {"Retry-After": {"schema": {"type": "integer"}}}

router = APIRouter(
    prefix="/auth", tags=["Authentication"],
    responses={status: ERROR_RESPONSES[status] for status in (422, 500)},
)


@router.post(
    "/register", response_model=RegistrationResponse, status_code=201,
    responses={409: ERROR_RESPONSES[409], 503: AUTH_ERRORS[503]},
)
def register(payload: RegistrationRequest, service: AuthServiceDependency):
    user = service.register(payload.name, payload.email, payload.password.get_secret_value())
    return RegistrationResponse(
        id=user.id, name=user.name, email=user.email, is_verified=user.is_verified,
        message="Email verification is required. Check your email for the verification code.",
    )


@router.post("/verify-email", responses={400: AUTH_ERRORS[400]})
def verify_email(payload: VerifyEmailRequest, service: AuthServiceDependency) -> MessageResponse:
    service.verify_email(payload.email, payload.otp)
    return MessageResponse(message="Email verified. You can now log in.")


@router.post(
    "/resend-verification",
    responses={404: ERROR_RESPONSES[404], 409: ERROR_RESPONSES[409], 429: AUTH_ERRORS[429], 503: AUTH_ERRORS[503]},
)
def resend_verification(payload: AuthEmailRequest, service: AuthServiceDependency) -> MessageResponse:
    service.resend_verification(payload.email)
    return MessageResponse(message="A new verification code was sent.")


@router.post("/login", responses={401: AUTH_ERRORS[401], 403: AUTH_ERRORS[403]})
def login(payload: LoginRequest, response: Response, service: AuthServiceDependency) -> TokenResponse:
    token = service.login(payload.email, payload.password.get_secret_value())
    response.headers["Cache-Control"] = "no-store"
    return TokenResponse(access_token=token)
