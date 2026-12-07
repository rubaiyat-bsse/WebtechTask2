import logging
import os
from pathlib import Path


class Config:
    """Environment settings, with explicit overrides for isolated tests."""

    def __init__(self, overrides: dict | None = None):
        defaults = {
            "APP_ENV": "development",
            "LOG_LEVEL": "INFO",
            "MAX_COPIES": "50",
            "DATABASE_PATH": str(Path(__file__).resolve().parent.parent / "data/library.sqlite3"),
            "EMAIL_DELIVERY": None,
            "EMAIL_OTP_TTL_SECONDS": "600",
            "EMAIL_OTP_RESEND_SECONDS": "60",
            "JWT_SECRET": "",
            "JWT_ALGORITHM": "HS256",
            "JWT_ISSUER": "task2",
            "JWT_ACCESS_TTL_SECONDS": "900",
            "SMTP_HOST": "",
            "SMTP_PORT": "587",
            "SMTP_FROM": "",
            "SMTP_USERNAME": "",
            "SMTP_PASSWORD": "",
        }
        values = {key: os.environ.get(key, value) for key, value in defaults.items()}
        for key, value in (overrides or {}).items():
            if key not in defaults:
                raise ValueError(f"Unknown setting: {key}")
            values[key] = value

        self.APP_ENV = str(values["APP_ENV"])
        self.LOG_LEVEL = str(values["LOG_LEVEL"]).upper()
        self.MAX_COPIES = int(values["MAX_COPIES"])
        self.DATABASE_PATH = str(values["DATABASE_PATH"])
        self.EMAIL_DELIVERY = values["EMAIL_DELIVERY"]
        if self.EMAIL_DELIVERY is None:
            self.EMAIL_DELIVERY = "smtp" if self.APP_ENV == "production" else "console"
        self.EMAIL_OTP_TTL_SECONDS = int(values["EMAIL_OTP_TTL_SECONDS"])
        self.EMAIL_OTP_RESEND_SECONDS = int(values["EMAIL_OTP_RESEND_SECONDS"])
        self.JWT_SECRET = str(values["JWT_SECRET"])
        self.JWT_ALGORITHM = str(values["JWT_ALGORITHM"])
        self.JWT_ISSUER = str(values["JWT_ISSUER"]).strip()
        self.JWT_ACCESS_TTL_SECONDS = int(values["JWT_ACCESS_TTL_SECONDS"])
        self.SMTP_HOST = str(values["SMTP_HOST"]).strip()
        self.SMTP_PORT = int(values["SMTP_PORT"])
        self.SMTP_FROM = str(values["SMTP_FROM"]).strip()
        self.SMTP_USERNAME = str(values["SMTP_USERNAME"])
        self.SMTP_PASSWORD = str(values["SMTP_PASSWORD"])
        if self.APP_ENV not in {"development", "test", "production"}:
            raise ValueError("APP_ENV must be development, test, or production")
        if self.LOG_LEVEL not in logging.getLevelNamesMapping():
            raise ValueError("LOG_LEVEL must be a valid logging level")
        if self.MAX_COPIES < 1:
            raise ValueError("MAX_COPIES must be a positive integer")
        if not self.DATABASE_PATH.strip() or self.DATABASE_PATH == ":memory:":
            raise ValueError("DATABASE_PATH must be a file path; tests use a temporary file")
        if self.EMAIL_DELIVERY not in {"console", "smtp"}:
            raise ValueError("EMAIL_DELIVERY must be console or smtp")
        if self.APP_ENV == "production" and self.EMAIL_DELIVERY == "console":
            raise ValueError("Console email delivery is only available in development and test")
        if not 1 <= self.EMAIL_OTP_TTL_SECONDS <= 86400:
            raise ValueError("EMAIL_OTP_TTL_SECONDS must be between 1 and 86400")
        if not 1 <= self.EMAIL_OTP_RESEND_SECONDS <= 86400:
            raise ValueError("EMAIL_OTP_RESEND_SECONDS must be between 1 and 86400")
        if len(self.JWT_SECRET.strip().encode()) < 32:
            raise ValueError("JWT_SECRET must be set to a random secret with at least 32 bytes")
        if self.JWT_ALGORITHM != "HS256":
            raise ValueError("JWT_ALGORITHM must be HS256")
        if not self.JWT_ISSUER:
            raise ValueError("JWT_ISSUER must not be empty")
        if not 1 <= self.JWT_ACCESS_TTL_SECONDS <= 86400:
            raise ValueError("JWT_ACCESS_TTL_SECONDS must be between 1 and 86400")
        if self.EMAIL_DELIVERY == "smtp":
            if not self.SMTP_HOST or not self.SMTP_FROM:
                raise ValueError("SMTP_HOST and SMTP_FROM are required in SMTP mode")
            if not 1 <= self.SMTP_PORT <= 65535:
                raise ValueError("SMTP_PORT must be between 1 and 65535")
            if bool(self.SMTP_USERNAME) != bool(self.SMTP_PASSWORD):
                raise ValueError("Set both SMTP_USERNAME and SMTP_PASSWORD, or leave both empty")
