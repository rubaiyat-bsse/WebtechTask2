from datetime import timedelta

import pytest

from app.errors import ValidationFailed


def register(client, email="reset@example.com"):
    response = client.post("/auth/register", json={
        "name": "Reset User", "email": email, "password": "Old-password-123!",
    })
    assert response.status_code == 201, response.text


def code_from_console(capsys):
    output = capsys.readouterr().out
    return output.strip().rsplit(" ", 1)[-1]


def test_forgot_password_response_is_generic_for_existing_and_unknown(client, capsys):
    register(client)
    capsys.readouterr()
    known = client.post("/auth/forgot-password", json={"email": "reset@example.com"})
    code = code_from_console(capsys)
    unknown = client.post("/auth/forgot-password", json={"email": "nobody@example.com"})
    assert known.status_code == unknown.status_code == 200
    assert known.json() == unknown.json()
    assert len(code) == 6 and code.isdigit()


def test_reset_password_succeeds_and_otp_cannot_be_reused(client, capsys):
    register(client)
    capsys.readouterr()
    client.post("/auth/forgot-password", json={"email": "reset@example.com"})
    code = code_from_console(capsys)
    result = client.post("/auth/reset-password", json={
        "email": "reset@example.com", "otp": code, "new_password": "New-password-456!",
    })
    assert result.status_code == 200
    service = client.app.state.auth_service
    user = service.users.get_by_email("reset@example.com")
    assert service.password_hash.verify("New-password-456!", user.password_hash)
    again = client.post("/auth/reset-password", json={
        "email": "reset@example.com", "otp": code, "new_password": "Another-password-789!",
    })
    assert again.status_code == 422


@pytest.mark.parametrize("bad_code", ["000000", "999999"])
def test_reset_rejects_incorrect_otp(client, capsys, bad_code):
    register(client)
    capsys.readouterr()
    client.post("/auth/forgot-password", json={"email": "reset@example.com"})
    actual = code_from_console(capsys)
    if bad_code == actual:
        bad_code = f"{(int(actual) + 1) % 1_000_000:06d}"
    response = client.post("/auth/reset-password", json={
        "email": "reset@example.com", "otp": bad_code, "new_password": "New-password-456!",
    })
    assert response.status_code == 422


def test_reset_rejects_expired_otp(client, capsys):
    register(client)
    capsys.readouterr()
    client.post("/auth/forgot-password", json={"email": "reset@example.com"})
    code = code_from_console(capsys)
    client.app.state.memory_store.password_reset_otps[-1].expires_at -= timedelta(minutes=6)
    response = client.post("/auth/reset-password", json={
        "email": "reset@example.com", "otp": code, "new_password": "New-password-456!",
    })
    assert response.status_code == 422


def test_password_change_rejects_without_valid_bearer_token(client):
    response = client.post("/auth/change-password", json={
        "current_password": "Old-password-123!", "new_password": "New-password-456!",
    })
    assert response.status_code == 401
