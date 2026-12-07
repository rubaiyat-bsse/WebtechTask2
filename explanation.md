# Authentication and task ownership in the FastAPI lab

## What this project does

The starting project was **Bookshelf**, a FastAPI lab for library inventory and members. It already had layered routing, business rules, validation, request logging, and SQLite storage. The implementation described here adds account registration, email verification, JWT login, and personal task management to that app.

**Authentication** answers “Who is making this request?” Login proves the caller knows the account password, and a signed token carries that identity to later requests. **Authorization** answers “May this user act on this particular resource?” The task service enforces that a signed-in user can only access tasks owned by their account. A library member is a separate directory record and has no relationship to login credentials.

| Feature | Storage | Access policy |
| --- | --- | --- |
| Books and inventory | Existing SQLite file | Existing public API |
| Library member directory | Existing SQLite file | Existing public API |
| Login accounts and email verification codes | Python lists per FastAPI app instance | Registration, verification, resend, and login use their own checks |
| Personal tasks | Python list per FastAPI app instance | Verified account and a valid Bearer token. Access is scoped to that account. |
| Password reset records | Reserved empty Python list | Password change, forgot-password, and reset endpoints are pending |

Authentication and task data disappear when the application process restarts. Separate Uvicorn workers would have separate lists, so run this version with one worker. The existing SQLite file still persists books, members, and inventory counts across restarts.

## 1. Architecture and module responsibilities

[run.py](run.py) constructs the FastAPI app and starts Uvicorn on `127.0.0.1:8000`. Uvicorn listens for HTTP requests. The [app factory](app/__init__.py) creates the repositories and services, registers the routers, and installs shared exception handlers and request middleware. The services are kept on `app.state` so requests to the same instance share the same data.

A route is the HTTP entry point. A **schema** describes the JSON the client may send or receive. A **service** decides how to carry out the operation. A **repository** reads or changes stored records. Keeping these responsibilities distinct makes it possible to test account rules without sending email and to change storage without rewriting HTTP handlers.

| Module | Responsibility |
| --- | --- |
| [app/routes/auth.py](app/routes/auth.py) | Exposes registration, verification, resend, and login. Chooses response schemas and HTTP status codes. |
| [app/routes/tasks.py](app/routes/tasks.py) | Exposes task create, list, read, update, and delete. Gets the user's identity through FastAPI dependencies. |
| [app/auth_schemas.py](app/auth_schemas.py) and [app/task_schemas.py](app/task_schemas.py) | Define accepted input and public output using Pydantic. The public schemas omit password hashes, OTP hashes, and internal ownership and revocation fields. |
| [app/domain/user.py](app/domain/user.py) and [app/domain/task.py](app/domain/task.py) | Define frozen Pydantic records. Updates produce replacement records, which the repository saves under a lock. |
| [app/services/auth_service.py](app/services/auth_service.py) | Applies account and password rules. Coordinates registration, the OTP lifecycle, login, and token issuance. |
| [app/services/email_service.py](app/services/email_service.py) | Delivers a verification code to the local server console or through SMTP with STARTTLS. |
| [app/security.py](app/security.py) | Signs and verifies access tokens with PyJWT. Returns a typed user UUID and token version after verification. |
| [app/dependencies.py](app/dependencies.py) | Supplies services to routes and provides the reusable `get_current_user` dependency. |
| [app/repositories/auth_repository.py](app/repositories/auth_repository.py) | Stores accounts and OTP records in lists. Supports user lookup by email or UUID, updates, OTP replacement and removal, and atomic token version increments. |
| [app/services/task_service.py](app/services/task_service.py) and [app/repositories/task_repository.py](app/repositories/task_repository.py) | Create task UUIDs, apply owner-scoped lookups and mutations, and translate missing or inaccessible tasks into the same application error. |
| [app/config.py](app/config.py), [app/errors.py](app/errors.py), and [app/logging_context.py](app/logging_context.py) | Read and validate environment settings, define application errors, and carry the request ID into logs. |

The Bookshelf routes keep their existing behavior. Books support CRUD plus borrow and return. Domain rules prevent borrowing unavailable copies, returning too many copies, and deleting a book while copies are borrowed. Members support CRUD and case-insensitive email uniqueness. Their services use the existing SQLite repositories and transaction wrapper. The [Bookshelf README](README.md) explains those original lab endpoints and domain rules in more depth.

## 2. In-memory records

| Record | Fields and purpose |
| --- | --- |
| `User` | `id` is a random UUID. `name` is trimmed. `email` is the case-folded account lookup address, and `delivery_email` is the validated address from registration used for email delivery. `password_hash` holds an Argon2id hash. `is_verified` starts as `false`. `token_version` starts at `1`. |
| `OTPRecord` | `user_id` links the code to one account. `code_hash` is a keyed digest. `expires_at` is a UTC deadline. `sent_at` is empty while delivery is pending and holds the successful delivery time afterward. `failed_attempts` counts wrong guesses against that code. |
| `Task` | `id` identifies the task, `owner_id` identifies the authenticated account that created it, and `title` and `completed` are its editable fields. |

The auth repository keeps separate `users`, `verification_otps`, and `password_reset_otps` lists. The task repository owns its own list. These stores scan their lists for lookups, which keeps the implementation small for this lab.

FastAPI can run synchronous handlers concurrently. Repository locks protect related state changes, such as checking for a duplicate email and inserting the new account, or marking a user verified and consuming the code. Task updates and deletion check both the task ID and owner ID under the same lock that performs the write. SMTP delivery happens outside the auth repository lock so a slow mail server does not block unrelated account operations.

## 3. Registration and email verification

### Register a user

1. `POST /auth/register` receives `name`, `email`, and `password`. Pydantic trims the name and requires 1–120 characters, validates email syntax, and requires a password of 15–128 characters. It preserves password whitespace and rejects extra JSON fields.
2. The service checks whether the normalized email is already registered. The repository checks again when it inserts the user and OTP together, so simultaneous requests for the same email cannot both create an account. A duplicate returns `409 Conflict`.
3. `pwdlib` hashes the password with Argon2id. A password hash lets the server verify a later submission without storing the original password. The account starts with `is_verified: false` and token version `1`.
4. Python's `secrets` module generates a random six-digit code, including possible leading zeros. The stored digest is HMAC-SHA256 over the verification purpose, the user's UUID, and the code, using a random key created for this app instance. Someone with a copy of the OTP records would still need the key to test guesses against the stored digests.
5. The email service sends the code. On successful delivery, the code becomes usable and its 10-minute default lifetime begins. If email delivery fails, the API returns `503 Service Unavailable` and the service removes the pending account and code so registration can be retried.
6. The route returns `201 Created` with public account fields and a message that email verification is required. The code is delivered through the configured channel.

### Verify or resend a code

`POST /auth/verify-email` accepts an email and an OTP as a six-character string of digits. The service finds the account and its active challenge, checks delivery state and expiration, then uses `hmac.compare_digest` to compare digests. Wrong codes count toward a limit of five attempts per code. Unknown accounts and invalid, expired, exhausted, or already-used codes all produce the same `400` response. The successful request marks the account verified and removes the challenge in the same critical section. A second request using that code fails.

`POST /auth/resend-verification` accepts the email of an unverified account. It enforces a 60-second default cooldown after a successful send. An early request returns `429 Too Many Requests` and a `Retry-After` header in seconds. An unknown email returns `404`, and an already verified account returns `409`. The service reserves a new code that differs from the previous one, sends it to the original delivery address on the account, and starts a fresh expiry and attempt counter. Requests cannot use a pending code during delivery. If delivery fails, the old record is restored with its original expiry and attempt count.

Console delivery prints the code to the server terminal for development and tests. SMTP delivery builds an email, upgrades the connection with STARTTLS, and authenticates only when credentials are configured. The HTTP response contains the verification message. The delivered code is kept out of the response and stored OTP fields.

## 4. Login, JWT verification, and revocation

`POST /auth/login` accepts an email and password. The service looks up the normalized email and asks Argon2id to verify the submitted password. For an unknown email it still verifies against a dummy hash, so that path also performs password-hashing work. An unknown email or a wrong password returns the same `401 Invalid email or password.` response. A correct password for an unverified account returns `403`.

A successful login returns a signed access token and `token_type: "bearer"`. The route sets `Cache-Control: no-store` on the token response. A JWT contains an encoded header, an encoded payload, and a signature. The payload can be read by the holder, so it contains an account ID and token metadata only. The signature proves the server issued the payload and that it has not been modified.

| Claim | Meaning |
| --- | --- |
| `sub` | The account UUID as a string. |
| `iat` | Issue time as integer seconds since the Unix epoch. |
| `exp` | Expiry as integer seconds since the Unix epoch. The default lifetime is 15 minutes. |
| `iss` | The expected issuer, `task2` by default. |
| `token_version` | The account's positive integer token version when login issued the token. |

The signing algorithm is explicitly configured as `HS256`, which uses an HMAC signature with a shared secret. PyJWT verifies the signature against the configured secret and allowed algorithm, checks the issuer and timestamps, and requires all five claims. The application additionally checks that the timestamps are integers, expiry follows issuance, the subject is a UUID, and the token version is a positive integer.

### How FastAPI runs the dependency

Every task route declares a parameter such as `user: CurrentUser`. In [app/dependencies.py](app/dependencies.py), `CurrentUser` expands to `Annotated[User, Depends(get_current_user)]`. `Depends` tells FastAPI to call the dependency and pass its return value into that parameter.

1. FastAPI matches the route and resolves its dependencies before calling the handler. `HTTPBearer` parses the `Authorization: Bearer <access_token>` header, and the auth-service provider retrieves the service from `app.state`.
2. `get_current_user` calls the shared JWT verifier. The dependency then looks up the signed subject in the in-memory user list and checks that the account exists, is verified, and still has the same token version.
3. On failure, the dependency raises an application error. The global error handler returns `401` with `WWW-Authenticate: Bearer`, and the route body does not run. On success, FastAPI supplies the verified `User` object to the route.

A token can have a valid signature and still be revoked. Suppose a login issues a token with version `1`. Calling `increment_token_version(user_id)` changes the stored account to version `2`. Every later request carrying version `1` fails authentication, even before that token's scheduled expiry. A fresh login issues version `2`. The helper is internal and available for future password changes and resets. Tokens issued before the version claim was added also require a fresh login.

## 5. How task ownership is enforced

The server gets the owner ID from `user.id`, which came from the verified token and corresponding account. The request bodies accept a title and a completion flag. A supplied `owner_id` is an unexpected field and causes a `422` validation error. A query parameter also cannot change whose tasks are listed.

When a route accepts a task UUID, the repository looks for both that UUID and the caller's owner UUID. For example, if Bob sends the UUID of Alice's task, the repository finds no match for the pair `(Alice's task UUID, Bob's account UUID)`. The request returns the same `404 Task does not exist.` as it would for a random UUID. The check applies to reading, updating, and deleting. Listing filters the entire result to the authenticated account.

| Method and path | Accepted input | Successful result |
| --- | --- | --- |
| `POST /tasks` | `title`, optional `completed` defaulting to `false` | `201` with the task and a `Location` header |
| `GET /tasks` | Bearer token | `200` with the caller's task array |
| `GET /tasks/{task_id}` | A UUID task ID | `200` with the requested task |
| `PUT /tasks/{task_id}` | Both `title` and `completed` | `200` with the replacement |
| `DELETE /tasks/{task_id}` | A UUID task ID | `204` with an empty body |

Titles are trimmed and must be 1–200 characters. `completed` is a JSON boolean. Public task responses contain `id`, `title`, and `completed`. Ownership is the permission rule. The app has no administrator or other role model.

## 6. Configuration and local setup

The direct dependencies are in [requirements.in](requirements.in) and the resolved, hash-locked versions are in [requirements.txt](requirements.txt). Authentication added `email-validator` for Pydantic email validation, `pwdlib[argon2]` for password hashing, and `PyJWT` for signed access tokens. Uvicorn, FastAPI, and Pydantic remain the server, framework, and validation tools.

From the project root on Linux, create a virtual environment if needed and install the locked packages. The following commands generate a fresh signing secret for the current shell without printing it and run the local server in console email mode.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --require-hashes -r requirements.txt
export JWT_SECRET="$(python -c 'import secrets; print(secrets.token_hex(32))')"
export EMAIL_DELIVERY=console
python run.py
```

For reusable settings, see [.env.example](.env.example). Export the settings into the shell before starting the application. When using a local `.env`, load it with `set -a`, `source .env`, and `set +a`. Set `JWT_SECRET` in the environment or in your ignored `.env` before starting. An empty or short secret causes startup to fail.

| Variable | Default or requirement |
| --- | --- |
| `APP_ENV` | `development`. Also supports `test` and `production`. |
| `JWT_SECRET` | Required. Generate at least 32 random bytes. The setup command represents those bytes as a hex string. |
| `JWT_ALGORITHM` | `HS256`, the supported algorithm. |
| `JWT_ISSUER` | `task2`. Issuance and verification use the same configured value. |
| `JWT_ACCESS_TTL_SECONDS` | `900` seconds. |
| `EMAIL_DELIVERY` | `console` in development and test, and `smtp` in production when unset. Production rejects console mode. |
| `EMAIL_OTP_TTL_SECONDS` | `600` seconds. |
| `EMAIL_OTP_RESEND_SECONDS` | `60` seconds. |
| `SMTP_HOST`, `SMTP_FROM`, `SMTP_PORT` | SMTP requires a host and sender. The default port is `587`. |
| `SMTP_USERNAME`, `SMTP_PASSWORD` | Optional credentials for SMTP. Configure both if the server requires authentication. |
| `LOG_LEVEL`, `MAX_COPIES`, `DATABASE_PATH` | Existing logging and library settings. Defaults are `INFO`, `50`, and `data/library.sqlite3` under the project root. |

## 7. Reproduce the flow in Postman

Use `http://127.0.0.1:8000` as the base URL. For requests with a body, select **Body → raw → JSON**. The OTP and token below use Postman variables.

| Step | Request | Example request body | Expected response |
| --- | --- | --- | --- |
| 1 | `POST /auth/register` | `{"name":"Ayesha Rahman","email":"ayesha@example.com","password":"a local demo passphrase"}` | `201` with an account UUID and `"is_verified":false` |
| 2 | Optional `POST /auth/resend-verification` | `{"email":"ayesha@example.com"}` | `200 {"message":"A new verification code was sent."}` after the cooldown |
| 3 | `POST /auth/verify-email` | `{"email":"ayesha@example.com","otp":"{{verification_code}}"}` | `200 {"message":"Email verified. You can now log in."}` |
| 4 | `POST /auth/login` | `{"email":"ayesha@example.com","password":"a local demo passphrase"}` | `200 {"access_token":"<signed JWT>","token_type":"bearer"}` |
| 5 | `POST /tasks` | `{"title":"Review lab notes"}` | `201`, a body containing the new task UUID, and its `Location` header |
| 6 | `GET /tasks` | | `200` with your tasks |

Set `verification_code` to the most recent code from the server terminal. For steps 5 and 6, put the login response's `access_token` in Postman's **Authorization → Bearer Token** field. Use the UUID returned by step 5 to try the individual read, update, and delete endpoints.

To verify ownership, register and verify a second account, then sign in as that account and try to fetch or update the first account's task by UUID. Expect `404`. Repeat without an Authorization header and expect `401`. The second account's task list only shows its own tasks.

Errors use `application/problem+json`. For example, a protected task request with a missing or unusable token returns a response like this.

```json
{
  "type": "/problems/invalid_access_token",
  "title": "Unauthorized",
  "status": 401,
  "detail": "Missing or invalid access token.",
  "instance": "/tasks",
  "requestId": "a1b2c3d4e5f6"
}
```

The server returns the request ID in `X-Request-ID` as well, so the same ID can be used to locate the request in logs.

## 8. Testing and observed results

Run the complete suite with `python -m pytest -q` after activating `.venv`. The last full run reported **78 passed**. For only the new feature tests, run the following command.

```bash
python -m pytest -q tests/test_registration.py tests/test_auth.py tests/test_task_authorization.py
```

| Test module | What it verifies |
| --- | --- |
| [tests/test_registration.py](tests/test_registration.py) | Registration response, Argon2id hashing, keyed OTP storage and expiry, duplicate email rejection, invalid inputs, and ability to retry after failed email delivery. |
| [tests/test_auth.py](tests/test_auth.py) | Verification and one-time consumption, expired codes, attempt limits, resend cooldown and replacement, failed resend recovery, generic login failures, and JWT claim and signature checks. |
| [tests/test_task_authorization.py](tests/test_task_authorization.py) | Missing or malformed tokens, wrong signatures, unknown users, expired tokens, valid tokens, revocation and fresh login, and ownership checks for task creation, listing, reading, updating, and deleting. |
| Existing library tests | Books, members, inventory rules, storage, request IDs, and HTTP error behavior. |

A live Uvicorn test used console delivery and a shortened resend cooldown. It observed `201` for registration, `429` for an early resend, `200` for resend after the cooldown, `400` when using a replaced or consumed code, `403` when attempting login before verification with the correct password, `401` for a wrong password, and `200` for verified login. It also verified the issued token's signature, subject, issuer, and 900-second lifetime. The task routes were verified through FastAPI's HTTP test client with two separate accounts. OpenAPI also advertises Bearer authentication on all five task routes.

Live SMTP delivery remains unverified. The tests use local console output or substitute email delivery to check the behavior without external mail credentials.
