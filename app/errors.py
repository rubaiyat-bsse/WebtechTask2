"""Application exceptions. HTTP mappings belong to the web layer, not here."""


class AppError(Exception):
    def __init__(self, detail: str, errors: list[dict[str, str]] | None = None):
        super().__init__(detail)
        self.detail = detail
        self.errors = errors or []


class ValidationFailed(AppError):
    pass


class NotFound(AppError):
    pass


class Conflict(AppError):
    pass


class EmailDeliveryFailed(AppError):
    pass


class InvalidVerificationCode(AppError):
    pass


class InvalidCredentials(AppError):
    pass


class InvalidAccessToken(AppError):
    def __init__(self):
        super().__init__("Missing or invalid access token.")


class EmailNotVerified(AppError):
    pass


class ResendTooSoon(AppError):
    def __init__(self, retry_after: int):
        super().__init__("Please wait before requesting another verification code.")
        self.retry_after = retry_after
