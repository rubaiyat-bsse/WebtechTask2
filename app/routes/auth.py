from fastapi import APIRouter

from app.dependencies import AuthServiceDependency, CurrentUserDependency
from app.schemas import (ERROR_RESPONSES, RegistrationRead, UserRegister, EmailOTPInput,
                         EmailInput, PasswordChangeInput, ForgotPasswordInput, ResetPasswordInput)

router = APIRouter(prefix="/auth", tags=["Authentication"], responses=ERROR_RESPONSES)


@router.post("/register", response_model=RegistrationRead, status_code=201)
def register(payload: UserRegister, service: AuthServiceDependency):
    user = service.register(**payload.model_dump())
    return {"user": user, "message": "Registration created; verify your email to activate the account."}


@router.post("/verify-email")
def verify_email(payload: EmailOTPInput, service: AuthServiceDependency):
    user = service.verify_email(payload.email, payload.otp)
    return {"message": "Email verified", "user": user}


@router.post("/resend-verification-otp")
def resend_verification(payload: EmailInput, service: AuthServiceDependency):
    return service.resend_verification(payload.email)


@router.post("/forgot-password")
def forgot_password(payload: ForgotPasswordInput, service: AuthServiceDependency):
    return service.forgot_password(payload.email)


@router.post("/reset-password")
def reset_password(payload: ResetPasswordInput, service: AuthServiceDependency):
    service.reset_password(payload.email, payload.otp, payload.new_password)
    return {"message": "Password reset; authenticate again with the new password"}


@router.post("/change-password")
def change_password(payload: PasswordChangeInput,
                    user: CurrentUserDependency, service: AuthServiceDependency):
    service.change_password(user, payload.current_password, payload.new_password)
    return {"message": "Password changed; authenticate again"}
