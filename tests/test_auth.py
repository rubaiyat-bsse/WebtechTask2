import secrets
from datetime import UTC, datetime
from uuid import UUID

import jwt
import pytest

from app.errors import EmailDeliveryFailed
from app.security import verify_access_token

pytestmark = pytest.mark.integration

EMAIL = "reader@example.com"
PASSWORD = "a demo passphrase"


@pytest.fixture
def account(app, client, monkeypatch):
    deliveries = []
    monkeypatch.setattr(
        app.state.auth_service.email,
        "send_verification_code",
        lambda recipient, code: deliveries.append((recipient, code)),
    )
    response = client.post("/auth/register", json={"name": "Reader", "email": EMAIL, "password": PASSWORD})
    assert response.status_code == 201
    return UUID(response.json()["id"]), deliveries


def test_verify_email_and_login(app, client, account, assert_problem):
    user_id, deliveries = account
    _, otp = deliveries[-1]
    credentials = {"email": EMAIL.upper(), "password": PASSWORD}

    unverified = assert_problem(client.post("/auth/login", json=credentials), 403)
    assert unverified["detail"] == "Verify your email before logging in."

    wrong_password = client.post("/auth/login", json={**credentials, "password": "wrong"})
    missing_user = client.post("/auth/login", json={**credentials, "email": "unknown@example.com"})
    incorrect = assert_problem(wrong_password, 401)
    unknown = assert_problem(missing_user, 401)
    assert incorrect["detail"] == unknown["detail"] == "Invalid email or password."

    verify_request = {"email": EMAIL.upper(), "otp": otp}
    verified = client.post("/auth/verify-email", json=verify_request)
    assert verified.status_code == 200
    assert verified.json() == {"message": "Email verified. You can now log in."}
    assert app.state.auth_service.repository.find_user_by_id(user_id).is_verified
    assert app.state.auth_service.repository.verification_otps == []
    assert_problem(client.post("/auth/verify-email", json=verify_request), 400)
    assert_problem(client.post("/auth/resend-verification", json={"email": EMAIL}), 409)

    login = client.post("/auth/login", json=credentials)
    assert login.status_code == 200
    assert login.headers["Cache-Control"] == "no-store"
    assert login.json()["token_type"] == "bearer"
    token = login.json()["access_token"]
    config = app.state.config
    verified_claims = verify_access_token(config, token)
    assert verified_claims.user_id == user_id
    assert verified_claims.token_version == 1
    claims = jwt.decode(token, config.JWT_SECRET, algorithms=["HS256"], issuer=config.JWT_ISSUER)
    assert claims["sub"] == str(user_id)
    assert claims["iss"] == config.JWT_ISSUER
    assert claims["exp"] - claims["iat"] == config.JWT_ACCESS_TTL_SECONDS
    assert claims["token_version"] == 1
    assert set(claims) == {"sub", "exp", "iat", "iss", "token_version"}

    tampered = jwt.encode(claims, secrets.token_hex(32), algorithm="HS256")
    with pytest.raises(jwt.InvalidSignatureError):
        verify_access_token(config, tampered)

    invalid_claims = [
        {**claims, "iss": "different-issuer"},
        {**claims, "exp": claims["iat"] - 1},
        {**claims, "iat": claims["iat"] + 600},
        {**claims, "sub": "invalid-user-id"},
        {**claims, "token_version": True},
        {key: value for key, value in claims.items() if key != "exp"},
        {key: value for key, value in claims.items() if key != "token_version"},
    ]
    for claims_to_sign in invalid_claims:
        with pytest.raises(jwt.InvalidTokenError):
            verify_access_token(config, jwt.encode(claims_to_sign, config.JWT_SECRET, algorithm="HS256"))
    with pytest.raises(jwt.InvalidAlgorithmError):
        verify_access_token(config, jwt.encode(claims, config.JWT_SECRET, algorithm="HS384"))


def test_resend_replaces_old_code(app, client, account, assert_problem):
    user_id, deliveries = account
    _, original_code = deliveries[-1]
    body = {"email": EMAIL.upper()}
    early = client.post("/auth/resend-verification", json=body)
    assert_problem(early, 429)
    assert 1 <= int(early.headers["Retry-After"]) <= 60
    assert len(deliveries) == 1

    service = app.state.auth_service
    otp = service.repository.find_verification_otp(user_id)
    service.repository.save_verification_otp(otp.model_copy(update={"sent_at": otp.sent_at - service.resend_delay}))

    resend = client.post("/auth/resend-verification", json=body)
    assert resend.status_code == 200
    assert resend.json() == {"message": "A new verification code was sent."}
    recipient, new_code = deliveries[-1]
    assert len(deliveries) == 2
    assert recipient == EMAIL
    assert new_code != original_code
    assert_problem(client.post("/auth/verify-email", json={**body, "otp": original_code}), 400)
    assert client.post("/auth/verify-email", json={**body, "otp": new_code}).status_code == 200


def test_expired_code_is_rejected(app, client, account, assert_problem):
    user_id, deliveries = account
    repository = app.state.auth_service.repository
    otp = repository.find_verification_otp(user_id)
    repository.save_verification_otp(otp.model_copy(update={"expires_at": datetime.now(UTC)}))
    _, code = deliveries[-1]

    assert_problem(client.post("/auth/verify-email", json={"email": EMAIL, "otp": code}), 400)
    assert not repository.find_user_by_id(user_id).is_verified


def test_wrong_codes_exhaust_attempt_limit(app, client, account, assert_problem):
    user_id, deliveries = account
    _, actual_code = deliveries[-1]
    wrong_code = f"{(int(actual_code) + 1) % 1_000_000:06d}"
    for _ in range(5):
        assert_problem(client.post("/auth/verify-email", json={"email": EMAIL, "otp": wrong_code}), 400)

    assert_problem(client.post("/auth/verify-email", json={"email": EMAIL, "otp": actual_code}), 400)
    assert not app.state.auth_service.repository.find_user_by_id(user_id).is_verified


def test_failed_resend_preserves_previous_code(app, client, account, monkeypatch, assert_problem):
    user_id, deliveries = account
    service = app.state.auth_service
    otp = service.repository.find_verification_otp(user_id)
    previous = otp.model_copy(update={"sent_at": otp.sent_at - service.resend_delay})
    service.repository.save_verification_otp(previous)

    def unavailable(recipient, code):
        raise EmailDeliveryFailed("Verification email could not be sent. Please try again.")

    monkeypatch.setattr(service.email, "send_verification_code", unavailable)
    assert_problem(client.post("/auth/resend-verification", json={"email": EMAIL}), 503)
    assert service.repository.find_verification_otp(user_id) == previous
    assert client.post("/auth/verify-email", json={"email": EMAIL, "otp": deliveries[-1][1]}).status_code == 200
