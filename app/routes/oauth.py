from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from authlib.oauth2.rfc6749.errors import OAuth2Error
from html import escape
from urllib.parse import parse_qs

from app.dependencies import AuthServiceDependency
from app.services.oauth_service import FastAPIOAuthRequest, make_oauth_request

router = APIRouter(prefix="/oauth", tags=["OAuth 2.0"])


async def _urlencoded_form(request: Request):
    raw = (await request.body()).decode("utf-8")
    return {key: values[-1] for key, values in parse_qs(raw, keep_blank_values=True).items()}


def _server(request):
    return request.app.state.oauth_server


@router.get("/authorize")
def authorize(request: Request):
    # The OAuth library validates the request before login UI is shown.
    oauth_request = make_oauth_request(request)
    try:
        if oauth_request.payload.data.get("code_challenge_method") != "S256":
            from authlib.oauth2.rfc6749.errors import InvalidRequestError
            raise InvalidRequestError("PKCE S256 is required")
        grant = _server(request).get_authorization_grant(oauth_request)
        grant.validate_authorization_request()
    except OAuth2Error as exc:
        return _server(request).handle_error_response(oauth_request, exc)
    hidden = "".join(f'<input type="hidden" name="{escape(k, quote=True)}" value="{escape(v, quote=True)}">'
                      for k, v in request.query_params.items())
    return HTMLResponse(f'''<!doctype html><title>Sign in</title><h1>Sign in to authorize</h1>
      <form method="post" action="/oauth/authorize-login">{hidden}
      <label>Email <input name="email" type="email" required></label>
      <label>Password <input name="password" type="password" required></label>
      <button type="submit">Continue</button></form>''')


@router.post("/authorize-login")
async def authorize_login(request: Request, service: AuthServiceDependency):
    form = await _urlencoded_form(request)
    email, password = str(form.get("email", "")).strip().lower(), str(form.get("password", ""))
    user = service.users.get_by_email(email)
    if user is None or not service.password_hash.verify(password, user.password_hash) or not user.is_verified:
        return HTMLResponse("Invalid credentials or unverified email", status_code=401)
    oauth_params = {k: str(v) for k, v in form.items() if k not in {"email", "password"}}
    oauth_request = make_oauth_request(request, oauth_params)
    oauth_request.user = user
    response = _server(request).create_authorization_response(oauth_request, grant_user=user)
    return response


@router.post("/token")
async def token(request: Request):
    raw = await request.body()
    headers = dict(request.headers)
    headers["Content-Type"] = "application/x-www-form-urlencoded"
    oauth_request = FastAPIOAuthRequest(request.method, str(request.url), raw.decode(), headers)
    return _server(request).create_token_response(oauth_request)


@router.post("/revoke")
async def revoke(request: Request):
    form = await _urlencoded_form(request)
    value = str(form.get("token", ""))
    client_id = str(form.get("client_id", ""))
    client = _server(request).query_client(client_id)
    if client is None:
        return _server(request).handle_response(401,
            {"error": "invalid_client"}, {"Cache-Control": "no-store", "Pragma": "no-cache"})
    for item in request.app.state.memory_store.access_tokens:
        if item.client_id == client_id and (item.access_token == value or item.refresh_token == value):
            item.revoked = True
            item.refresh_revoked = True
    return HTMLResponse("", status_code=200)
