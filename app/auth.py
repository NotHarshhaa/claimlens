"""Demo sign-in: seeded users with roles and authority limits, issued as signed JWTs (OIDC-ready seam)."""
import secrets
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import settings

# kind "human" can record decisions; kind "service" never can.
USERS = {
    "ada":     {"name": "Ada (Claims Handler)",   "role": "adjuster",        "kind": "human",   "authority_limit": 10_000},
    "sam":     {"name": "Sam (Senior Adjuster)",  "role": "senior_adjuster", "kind": "human",   "authority_limit": 50_000},
    "sia":     {"name": "Sia (SIU Investigator)", "role": "siu",             "kind": "human",   "authority_limit": 0},
    "otto":    {"name": "Otto (Auditor)",         "role": "auditor",         "kind": "human",   "authority_limit": 0},
    "svc-nba": {"name": "NBA engine",             "role": "service",         "kind": "service", "authority_limit": 0},
}

_bearer = HTTPBearer(auto_error=False)


def issue_token(user_id: str, now_as: str | None = None) -> str:
    """`now_as` is the token in use, if any: in the public demo, switching roles keeps the visitor's own claims."""
    if not settings.allow_demo_auth:
        raise HTTPException(403, "demo token endpoint is disabled in production; use configured OIDC/SSO")
    if user_id not in USERS:
        raise HTTPException(404, "unknown user")
    claims = {"sub": user_id, **USERS[user_id], "exp": datetime.now(timezone.utc) + timedelta(hours=8)}
    if settings.public_demo:
        try:
            claims["visitor"] = _decode(now_as or "")["visitor"]
        except (jwt.PyJWTError, KeyError):
            claims["visitor"] = secrets.token_hex(16)
    return jwt.encode(claims, settings.jwt_secret, algorithm="HS256")


def _decode(token: str) -> dict:
    return jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])


def current_user(cred: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> dict:
    if cred is None:
        raise HTTPException(401, "missing bearer token")
    try:
        claims = _decode(cred.credentials)
    except jwt.PyJWTError as e:
        raise HTTPException(401, f"invalid token: {e}") from e
    user = {"id": claims["sub"], **{k: claims[k] for k in ("name", "role", "kind", "authority_limit")}}
    if settings.public_demo:
        if not claims.get("visitor"):
            raise HTTPException(401, "invalid token: no visitor")
        user["visitor"] = claims["visitor"]
    return user


def require_role(*roles: str):
    def dep(user: dict = Depends(current_user)) -> dict:
        if user["role"] not in roles:
            raise HTTPException(403, f"role {user['role']} cannot do this")
        return user

    return dep
