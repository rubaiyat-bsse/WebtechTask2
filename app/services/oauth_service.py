"""Authlib-backed OAuth 2 authorization server with list-backed persistence."""
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlencode
from collections import defaultdict

from authlib.oauth2 import AuthorizationServer
from authlib.oauth2.rfc6749 import OAuth2Request
from authlib.oauth2.rfc6749.grants import AuthorizationCodeGrant, RefreshTokenGrant
from authlib.oauth2.rfc7636 import CodeChallenge
from authlib.oauth2.rfc6750 import BearerTokenGenerator


class FastAPIOAuthRequest(OAuth2Request):
    """Authlib payload adapter for already parsed Starlette query/form fields."""
    def __init__(self, method, uri, body=None, headers=None, query=None):
        super().__init__(method, uri, body, headers)
        values = {}
        for key, value in parse_qs(query or "", keep_blank_values=True).items():
            values[key] = value[-1]
        for key, value in parse_qs(body or "", keep_blank_values=True).items():
            values[key] = value[-1]
        self._values = values
        self.payload = OAuthPayload(self._values)

    @property
    def data(self): return self._values
    @property
    def datalist(self):
        result = defaultdict(list)
        for key, value in self._values.items(): result[key].append(value)
        return result
    @property
    def args(self): return self._values
    @property
    def form(self): return self._values


class OAuthPayload:
    def __init__(self, values): self.data = values
    @property
    def datalist(self):
        result = defaultdict(list)
        for key, value in self.data.items(): result[key].append(value)
        return result
    @property
    def response_type(self): return self.data.get("response_type")
    @property
    def client_id(self): return self.data.get("client_id")
    @property
    def grant_type(self): return self.data.get("grant_type")
    @property
    def redirect_uri(self): return self.data.get("redirect_uri")
    @property
    def scope(self): return self.data.get("scope")
    @property
    def state(self): return self.data.get("state")
    def __getattr__(self, name): return self.data.get(name)


@dataclass
class OAuthClient:
    client_id: str
    redirect_uris: tuple[str, ...]
    scopes: tuple[str, ...] = ("profile", "tasks")
    client_secret: str | None = None

    def get_client_id(self): return self.client_id
    def get_default_redirect_uri(self): return self.redirect_uris[0]
    def get_allowed_scope(self, scope):
        requested = (scope or "profile tasks").split()
        if any(item not in self.scopes for item in requested):
            return None
        return " ".join(requested)
    def check_redirect_uri(self, uri): return uri in self.redirect_uris
    def check_client_secret(self, secret): return False
    def check_endpoint_auth_method(self, method, endpoint): return method == "none"
    def check_response_type(self, response_type): return response_type == "code"
    def check_grant_type(self, grant_type): return grant_type in {"authorization_code", "refresh_token"}


@dataclass
class AuthorizationCode:
    code: str
    client_id: str
    user_id: int
    redirect_uri: str
    scope: str
    code_challenge: str
    code_challenge_method: str
    expires_at: datetime
    def get_redirect_uri(self): return self.redirect_uri
    def get_scope(self): return self.scope


@dataclass
class OAuthToken:
    access_token: str
    refresh_token: str
    client_id: str
    user_id: int
    scope: str
    access_expires_at: datetime
    refresh_expires_at: datetime
    revoked: bool = False
    refresh_revoked: bool = False
    def check_client(self, client): return self.client_id == client.client_id
    def get_scope(self): return self.scope
    def get_expires_in(self): return max(0, int((self.access_expires_at - datetime.now(timezone.utc)).total_seconds()))
    def is_expired(self): return self.access_expires_at <= datetime.now(timezone.utc)
    def is_revoked(self): return self.revoked
    def get_user(self): return None
    def get_client(self): return None


class ListAuthorizationServer(AuthorizationServer):
    def __init__(self, store, users):
        super().__init__(scopes_supported=["profile", "tasks"])
        self.store, self.users = store, users
        self.register_grant(ListCodeGrant, [CodeChallenge(required=True)])
        self.register_grant(ListRefreshGrant)
        self.bearer_generator = BearerTokenGenerator(
            access_token_generator=lambda **kwargs: secrets.token_urlsafe(32),
            refresh_token_generator=lambda **kwargs: secrets.token_urlsafe(48),
            expires_generator=300,
        )
        self.register_token_generator("default", self.bearer_generator)

    def create_oauth2_request(self, request):
        # Starlette's Request is adapted into Authlib's protocol request object;
        # grant and token validation remain inside Authlib.
        if isinstance(request, OAuth2Request):
            return request
        raise TypeError("Expected an Authlib OAuth2Request adapter")

    def handle_response(self, status, body, headers):
        from fastapi.responses import Response
        if isinstance(body, dict):
            import json
            return Response(json.dumps(body), status_code=status, headers=dict(headers),
                            media_type="application/json")
        return Response(str(body), status_code=status, headers=dict(headers))

    def send_signal(self, name, **kwargs):
        # Framework integrations may attach listeners; this application has none.
        return None

    def query_client(self, client_id):
        return next((c for c in self.store.oauth_clients if c.client_id == client_id), None)

    def save_token(self, token, request):
        now = datetime.now(timezone.utc)
        item = OAuthToken(token["access_token"], token.get("refresh_token", ""),
                          request.client.client_id, request.user.id, token.get("scope", ""),
                          now + timedelta(seconds=token.get("expires_in", 300)),
                          now + timedelta(days=14))
        self.store.access_tokens.append(item)
        if item.refresh_token:
            self.store.refresh_tokens.append(item)

class ListCodeGrant(AuthorizationCodeGrant):
    TOKEN_ENDPOINT_AUTH_METHODS = ["none"]
    def save_authorization_code(self, code, request):
        payload = request.payload
        store = self.server.store
        store.authorization_codes.append(AuthorizationCode(
            code, request.client.client_id, request.user.id, payload.redirect_uri,
            request.scope, payload.code_challenge, payload.code_challenge_method,
            datetime.now(timezone.utc) + timedelta(minutes=5)))
    def query_authorization_code(self, code, client):
        record = next((c for c in self.server.store.authorization_codes
                       if c.code == code and c.client_id == client.client_id), None)
        if record and record.expires_at > datetime.now(timezone.utc): return record
        return None
    def delete_authorization_code(self, authorization_code):
        self.server.store.authorization_codes.remove(authorization_code)
    def authenticate_user(self, authorization_code):
        return self.server.users.get(authorization_code.user_id)


class ListRefreshGrant(RefreshTokenGrant):
    TOKEN_ENDPOINT_AUTH_METHODS = ["none"]
    INCLUDE_NEW_REFRESH_TOKEN = True
    def authenticate_refresh_token(self, refresh_token):
        return next((t for t in self.server.store.refresh_tokens
                     if t.refresh_token == refresh_token and not t.refresh_revoked
                     and t.refresh_expires_at > datetime.now(timezone.utc)), None)
    def authenticate_user(self, credential): return self.server.users.get(credential.user_id)
    def revoke_old_credential(self, credential): credential.refresh_revoked = True


def make_oauth_request(request, form=None):
    query = dict(request.query_params)
    if form:
        query.update(form)
    headers = dict(request.headers)
    headers["Content-Type"] = "application/x-www-form-urlencoded"
    return FastAPIOAuthRequest(request.method, str(request.url), query=urlencode(query), headers=headers)
