import hmac
import re
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from app.errors import EmailDeliveryFailed

pytestmark = pytest.mark.integration


def test_registration_stores_hashes_and_rejects_duplicate_email(app, client, capsys, assert_problem):
    password = "  a demo passphrase  "
    payload = {"name": " Ayesha ", "email": "ayesha@example.com", "password": password}
    started = datetime.now(UTC)

    response = client.post("/auth/register", json=payload)
    assert response.status_code == 201
    public_user = response.json()
    user_id = UUID(public_user["id"])
    assert public_user == {
        "id": str(user_id),
        "name": "Ayesha",
        "email": "ayesha@example.com",
        "is_verified": False,
        "message": "Email verification is required. Check your email for the verification code.",
    }
    delivered = capsys.readouterr().out
    match = re.search(r"To: ayesha@example\.com \| Verification code: (\d{6})\b", delivered)
    assert match
    code = match.group(1)

    service = app.state.auth_service
    repository = service.repository
    user = repository.find_user_by_id(user_id)
    assert user == repository.find_user_by_email(" AYESHA@example.com ")
    assert user.password_hash.startswith("$argon2id$")
    assert service.password_hasher.verify(password, user.password_hash)
    assert not service.password_hasher.verify(password.strip(), user.password_hash)

    otp, = repository.verification_otps
    otp_payload = f"verify-email:{user_id}:{code}".encode()
    assert otp.user_id == user_id
    assert otp.code_hash == hmac.digest(service.otp_key, otp_payload, "sha256").hex()
    assert started + timedelta(minutes=10) <= otp.expires_at <= datetime.now(UTC) + timedelta(minutes=10)
    assert repository.password_reset_otps == []

    duplicate = client.post("/auth/register", json={**payload, "email": " AYESHA@EXAMPLE.COM "})
    assert assert_problem(duplicate, 409)["detail"] == "An account with this email already exists"
    assert len(repository.users) == len(repository.verification_otps) == 1
    assert "Verification code:" not in capsys.readouterr().out


@pytest.mark.parametrize("field, value", [
    ("name", "  "),
    ("email", "invalid"),
    ("password", "too short"),
])
def test_invalid_registration_leaves_storage_empty(app, client, assert_problem, field, value):
    payload = {"name": "Ayesha", "email": "ayesha@example.com", "password": "a demo passphrase"}
    response = client.post("/auth/register", json={**payload, field: value})
    body = assert_problem(response, 422)
    assert f"/{field}" in {error["pointer"] for error in body["errors"]}
    repository = app.state.auth_service.repository
    assert repository.users == repository.verification_otps == []


def test_email_delivery_failure_allows_retry(app, client, monkeypatch, assert_problem):
    def unavailable(recipient, code):
        raise EmailDeliveryFailed("Verification email could not be sent. Please try again.")

    service = app.state.auth_service
    payload = {"name": "Ayesha", "email": "ayesha@example.com", "password": "a demo passphrase"}
    with monkeypatch.context() as patch:
        patch.setattr(service.email, "send_verification_code", unavailable)
        assert_problem(client.post("/auth/register", json=payload), 503)

    assert service.repository.users == service.repository.verification_otps == []
    assert client.post("/auth/register", json=payload).status_code == 201
