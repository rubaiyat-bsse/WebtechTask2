# Authentication and email verification

This document tracks the authentication work currently present in the Bookshelf API. Update it when routes, storage, configuration, or security behavior changes.

## Current scope

The project implements registration, email verification, password reset, and an Authlib-backed OAuth 2 authorization-code flow with mandatory PKCE S256. OAuth client records are separate from application users. Records remain process-local in Python lists.

Existing books and member features continue to use SQLite. New authentication records use process-local Python lists. Restarting the application clears these authentication records, and multiple server workers do not share them. This is suitable for local development and coursework, not durable multi-instance deployment.

## Components

| Component | Responsibility |
| --- | --- |
| `app/domain/user.py` | User record: ID, name, normalized email, password hash, verification state |
| `app/repositories/memory_store.py` | List-backed store and `UserRepository`, isolating storage operations from services |
| `app/services/auth_service.py` | Registration, OTP issuance, verification, attempt limits, resend cooldown |
| `app/services/email_service.py` | Console and SMTP delivery implementations |
| `app/routes/auth.py` | HTTP endpoints for registration and email verification |
| `app/config.py` | Reads application and SMTP settings from environment variables |
| `app/schemas.py` | Strict request and response validation models |

`create_app()` in `app/__init__.py` creates one `MemoryStore`, chooses an email sender based on `EMAIL_BACKEND`, constructs the auth service, and mounts the auth router.

## Registration flow

`POST /auth/register` accepts JSON with `name`, `email`, and `password`:

```json
{
  "name": "Test User",
  "email": "reader@example.com",
  "password": "a-long-test-password"
}
```

The password must be 12–128 characters. The service trims the name, lowercases and trims the email, rejects a duplicate email, hashes the password using `pwdlib`'s recommended Argon2 configuration, and creates an unverified user. It then generates a six-digit OTP using `secrets`, stores its SHA-256 digest with the user ID, purpose, issue time, expiry, attempt count, and used flag, and sends the original code through the configured email service. The code is never returned by the HTTP endpoint.

Successful registration returns `201 Created` with the user (never the password or password hash) and a message. Duplicate emails return the existing API's `409` Problem Details response. A mail delivery failure is mapped to a generic `409` response; the user created during that failed registration is removed.

## OTP behavior

- OTPs contain exactly six decimal digits and expire five minutes after issue.
- Only a SHA-256 digest is stored; comparison uses `hmac.compare_digest`.
- Each OTP is associated with a user ID and the `email_verification` purpose.
- A verification code can be used once. Successful verification sets `user.is_verified` to `true` and marks the OTP used.
- At most five verification attempts are accepted for an OTP. The OTP is invalidated when the limit is reached.
- Resending is limited to one request per user per minute. A resend invalidates previous unused verification OTPs before issuing a replacement.
- Expired, used, missing, or incorrect codes are rejected. Unknown email addresses return `404`.

The one-minute limit is implemented against OTP issue times. A failed SMTP send currently leaves the newly created OTP record in memory (and registration removes the user but does not remove that OTP record); this is a cleanup edge case to address when adding persistent delivery/retry behavior.

## Email delivery

`EMAIL_BACKEND=console` selects `ConsoleEmailService`, which prints the recipient and OTP to the server terminal. This is the default intended for local development.

`EMAIL_BACKEND=smtp` selects `SMTPEmailService`. It builds a plain text message with Python's `email.message.EmailMessage`, uses Python's `smtplib`, and establishes encrypted transport. Port `587` uses STARTTLS; port `465` uses SMTP over SSL. SMTP connection, authentication, and sending errors are handled by the auth service and do not expose credentials or SMTP exception details in the HTTP response.

### SMTP environment variables

Set these in `.env` or the process environment:

```dotenv
EMAIL_BACKEND=smtp
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_SENDER_EMAIL=sender@gmail.com
SMTP_PASSWORD=your-app-password
```

For Gmail, use an eligible account's App Password, not its normal account password. Google may display the App Password with spaces for readability; enter the 16 characters without spaces. Keep `.env` private; `.env` is listed in `.gitignore`. The app reads process environment variables and does not itself load `.env`, so load it before starting the app:

```bash
set -a
source .env
set +a
python run.py
```

Use the sender address as `SMTP_SENDER_EMAIL`. The `email` sent to `/auth/register` is the destination inbox and can be the same address during a self-test.

### Send a real email test

Start the app after loading `.env`, then from another terminal register a new email address you can access:

```bash
curl -X POST http://127.0.0.1:8000/auth/register \
  -H 'Content-Type: application/json' \
  -d '{"name":"SMTP Test","email":"your-inbox@example.com","password":"Test-password-123!"}'
```

The API response should be `201`. Check the recipient inbox and spam folder. Submit the emailed code:

```bash
curl -X POST http://127.0.0.1:8000/auth/verify-email \
  -H 'Content-Type: application/json' \
  -d '{"email":"your-inbox@example.com","otp":"123456"}'
```

Replace the sample address and OTP. A successful response says `Email verified`. Use a fresh address per registration because duplicate addresses are rejected. Restart the app after changing environment variables.

## Endpoints

| Method | Path | Request | Success |
| --- | --- | --- | --- |
| `POST` | `/auth/register` | `name`, `email`, `password` | `201`, user and verification message; sends OTP |
| `POST` | `/auth/verify-email` | `email`, six-digit `otp` | `200`, verified user and message |
| `POST` | `/auth/resend-verification-otp` | `email` | `200`, generic delivery message |
| `POST` | `/auth/forgot-password` | `email` | `200`, same generic response whether the account exists |
| `POST` | `/auth/reset-password` | `email`, six-digit `otp`, `new_password` | `200`, password reset; OTP consumed |
| `POST` | `/auth/change-password` | Bearer token, current password, new password | `200`, password changed and existing tokens invalidated |
| `GET` | `/oauth/authorize` | OAuth query parameters | Login page after Authlib validates client, redirect, grant, and PKCE |
| `POST` | `/oauth/authorize-login` | Login form and OAuth parameters | Redirects to client with authorization code and state |
| `POST` | `/oauth/token` | Form-encoded authorization-code or refresh grant | Standard OAuth JSON token response |
| `POST` | `/oauth/revoke` | Form-encoded token | `200`, matching credential revoked |

Password reset OTPs are separate from verification OTPs. They are six digits, SHA-256 digested, expire after five minutes, allow at most five attempts, and are single-use. Reset requests always return the same public response. Password reset and change invalidate that user's access and refresh token records.

OAuth client ID is `bookshelf-postman`, with registered callbacks `https://oauth.pstmn.io/v1/callback` and `http://localhost:8080/callback`. Authorization requires `response_type=code`, `state`, a PKCE challenge, and `code_challenge_method=S256`. The login page authenticates using the existing user list and rejects bad credentials and unverified users. Authlib handles authorization-code grant validation, code issuance/exchange, and PKCE verifier checking.

Access tokens are opaque bearer strings with a five-minute lifetime. Refresh tokens are associated with the same user and client and expire after 14 days. Authlib's refresh grant rotates refresh tokens; the old token is invalidated on exchange. `get_current_user` checks token membership, expiry, revocation, and resolves the user server-side. The token response uses OAuth JSON fields: `access_token`, `token_type`, `expires_in`, `refresh_token`, and `scope`.

Postman setup: OAuth 2.0 Authorization Code (With PKCE), client ID `bookshelf-postman`, callback `https://oauth.pstmn.io/v1/callback`, authorization URL `http://127.0.0.1:8000/oauth/authorize`, token URL `http://127.0.0.1:8000/oauth/token`, and S256. The browser login page collects credentials; tokens are exchanged at the token endpoint, never passed in URLs.

Request fields are strict; unknown fields are rejected. The API uses the project's centralized Problem Details format for application errors and validation errors.

## Setup and dependency notes

The runtime requirements include FastAPI, Uvicorn, Authlib, and `pwdlib[argon2]`. Direct dependencies are listed in `requirements.in`; pinned versions and hashes are maintained in `requirements.txt`.

Typical setup:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Install from the lock file with `python -m pip install --require-hashes -r requirements.txt`.

## Next implementation steps

1. Add automated tests for correct, incorrect, expired, and reused OTPs; attempt limits; resend cooldown and invalidation; and SMTP behavior with a mocked SMTP server.
2. Clean up OTP records when delivery fails and consider generic responses for unknown resend addresses to reduce account enumeration.
3. Add explicit email verification and password reset services as separate use cases.
4. Integrate Authlib's authorization-code flow with PKCE and reject unverified users before issuing authorization codes.
5. Add bearer-token authentication and task ownership rules before exposing authenticated task operations.
6. Replace in-memory repositories with a durable database only if/when that storage requirement changes; preserve service-facing repository contracts.
