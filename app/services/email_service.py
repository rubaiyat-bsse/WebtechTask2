import smtplib
import ssl
from email.message import EmailMessage

from app.config import Config
from app.errors import EmailDeliveryFailed


class EmailService:
    def __init__(self, config: Config):
        self.config = config

    def send_verification_code(self, recipient: str, code: str) -> None:
        if self.config.EMAIL_DELIVERY == "console":
            print(f"[development email] To: {recipient} | Verification code: {code}", flush=True)
            return

        message = EmailMessage()
        message["From"] = self.config.SMTP_FROM
        message["To"] = recipient
        message["Subject"] = "Verify your email address"
        message.set_content(f"Your verification code is {code}.")

        try:
            with smtplib.SMTP(self.config.SMTP_HOST, self.config.SMTP_PORT, timeout=10) as smtp:
                smtp.starttls(context=ssl.create_default_context())
                if self.config.SMTP_USERNAME:
                    smtp.login(self.config.SMTP_USERNAME, self.config.SMTP_PASSWORD)
                smtp.send_message(message)
        except (OSError, smtplib.SMTPException):
            raise EmailDeliveryFailed("Verification email could not be sent. Please try again.") from None
