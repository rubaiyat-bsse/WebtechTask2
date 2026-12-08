import smtplib
import ssl
from email.message import EmailMessage


class ConsoleEmailService:
    def send_verification(self, recipient: str, code: str) -> None:
        print(f"Verification code for {recipient}: {code}")


class SMTPEmailService:
    def __init__(self, host: str, port: int, sender: str, password: str):
        self.host, self.port, self.sender, self.password = host, port, sender, password

    def send_verification(self, recipient: str, code: str) -> None:
        message = EmailMessage()
        message["Subject"] = "Verify your email"
        message["From"] = self.sender
        message["To"] = recipient
        message.set_content(f"Your email verification code is {code}. It expires in five minutes.")
        context = ssl.create_default_context()
        if self.port == 465:
            with smtplib.SMTP_SSL(self.host, self.port, context=context, timeout=15) as smtp:
                smtp.login(self.sender, self.password)
                smtp.send_message(message)
        else:
            with smtplib.SMTP(self.host, self.port, timeout=15) as smtp:
                smtp.ehlo()
                smtp.starttls(context=context)
                smtp.ehlo()
                smtp.login(self.sender, self.password)
                smtp.send_message(message)
