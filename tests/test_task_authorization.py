import secrets
from datetime import UTC, datetime
from uuid import UUID, uuid4

import jwt
import pytest

pytestmark = pytest.mark.integration


@pytest.fixture
def sign_in(app, client, monkeypatch):
    codes = {}
    monkeypatch.setattr(app.state.auth_service.email, "send_verification_code", codes.__setitem__)

    def make_user(email):
        credentials = {"email": email, "password": "a demo passphrase"}
        registration = client.post("/auth/register", json={"name": "Reader", **credentials})
        assert registration.status_code == 201
        assert client.post("/auth/verify-email", json={"email": email, "otp": codes[email]}).status_code == 200
        login = client.post("/auth/login", json=credentials)
        assert login.status_code == 200
        return UUID(registration.json()["id"]), {"Authorization": f'Bearer {login.json()["access_token"]}'}

    return make_user


@pytest.mark.parametrize("authorization", [None, "Basic credentials", "Bearer malformed"])
def test_tasks_require_bearer_token(client, assert_problem, authorization):
    headers = {}
    if authorization is not None:
        headers["Authorization"] = authorization
    response = client.get("/tasks", headers=headers)
    assert assert_problem(response, 401)["detail"] == "Missing or invalid access token."
    assert response.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.parametrize("case", ["expired", "bad_signature", "unknown_user"])
def test_tasks_reject_unusable_tokens(app, client, assert_problem, sign_in, case):
    config = app.state.config
    user_id, _ = sign_in("reader@example.com")
    now = int(datetime.now(UTC).timestamp())
    key = config.JWT_SECRET
    claims = {
        "sub": str(user_id),
        "iss": config.JWT_ISSUER,
        "iat": now - 60,
        "exp": now + 60,
        "token_version": 1,
    }
    if case == "expired":
        claims["exp"] = now - 1
    elif case == "bad_signature":
        key = secrets.token_hex(32)
    else:
        claims["sub"] = str(uuid4())

    token = jwt.encode(claims, key, algorithm=config.JWT_ALGORITHM)
    response = client.get("/tasks", headers={"Authorization": f"Bearer {token}"})
    assert_problem(response, 401)
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_token_version_revokes_issued_tokens(app, client, assert_problem, sign_in):
    user_id, old_headers = sign_in("reader@example.com")
    assert client.get("/tasks", headers=old_headers).status_code == 200

    app.state.auth_service.repository.increment_token_version(user_id)
    rejected = client.get("/tasks", headers=old_headers)
    assert_problem(rejected, 401)
    assert rejected.headers["WWW-Authenticate"] == "Bearer"

    credentials = {"email": "reader@example.com", "password": "a demo passphrase"}
    login = client.post("/auth/login", json=credentials)
    assert login.status_code == 200
    current_headers = {"Authorization": f'Bearer {login.json()["access_token"]}'}
    assert client.get("/tasks", headers=current_headers).status_code == 200


def test_task_ownership_applies_to_every_operation(client, assert_problem, sign_in):
    alice_id, alice = sign_in("alice@example.com")
    _, bob = sign_in("bob@example.com")

    created = client.post("/tasks", headers=alice, json={"title": " Review notes "})
    assert created.status_code == 201
    alice_task = created.json()
    assert alice_task == {"id": alice_task["id"], "title": "Review notes", "completed": False}
    path = created.headers["Location"]
    assert path == f'/tasks/{alice_task["id"]}'

    # A caller cannot assign a task to another user's ID in the JSON body.
    forged_owner = {"owner_id": str(alice_id), "title": "Injected", "completed": True}
    assert_problem(client.post("/tasks", headers=bob, json=forged_owner), 422)
    bob_created = client.post("/tasks", headers=bob, json={"title": "Bob's task"})
    assert bob_created.status_code == 201
    assert client.get("/tasks", headers=alice).json() == [alice_task]
    assert client.get("/tasks", headers=bob, params={"owner_id": str(alice_id)}).json() == [bob_created.json()]

    task_update = {"title": "Reviewed notes", "completed": True}
    for method, payload in (("GET", {}), ("PUT", {"json": task_update}), ("DELETE", {})):
        foreign = client.request(method, path, headers=bob, **payload)
        missing = client.request(method, f"/tasks/{uuid4()}", headers=bob, **payload)
        assert assert_problem(foreign, 404)["detail"] == assert_problem(missing, 404)["detail"]

    assert client.get(path, headers=alice).json() == alice_task
    assert_problem(client.put(path, headers=alice, json=forged_owner), 422)
    updated = client.put(path, headers=alice, json=task_update)
    assert updated.status_code == 200
    assert updated.json() == {"id": alice_task["id"], **task_update}
    assert client.get(path, headers=alice).json() == updated.json()
    deleted = client.delete(path, headers=alice)
    assert deleted.status_code == 204
    assert deleted.content == b""
    assert_problem(client.get(path, headers=alice), 404)
