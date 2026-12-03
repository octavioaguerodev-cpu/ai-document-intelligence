"""Session endpoints for the SPA.

The SPA needs a cookie, not a bearer token, because the PDF viewer is an iframe:
a browser cannot attach an ``Authorization`` header to an iframe request. The
cookie is HttpOnly and SameSite=Lax, which also keeps it out of reach of
JavaScript in the page.
"""

from __future__ import annotations

import hmac

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from app.deps import client_key, get_state
from app.state import AppState

router = APIRouter(prefix="/api/auth", tags=["auth"])

COOKIE_NAME = "di_auth"


class SessionRequest(BaseModel):
    token: str


def _authenticated(state: AppState, request: Request) -> bool:
    expected = state.settings.auth_token
    if not expected:
        return True
    provided = request.cookies.get(COOKIE_NAME, "")
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        provided = header[7:].strip()
    return bool(provided) and hmac.compare_digest(provided, expected)


def _state_payload(
    state: AppState, request: Request, *, authenticated: bool | None = None
) -> dict[str, object]:
    return {
        "required": bool(state.settings.auth_token),
        "authenticated": (
            _authenticated(state, request) if authenticated is None else authenticated
        ),
        "reviewer": state.settings.reviewer_name,
    }


@router.get("/session")
def session_state(request: Request, state: AppState = Depends(get_state)):
    return _state_payload(state, request)


@router.post("/session")
def create_session(
    payload: SessionRequest,
    request: Request,
    response: Response,
    state: AppState = Depends(get_state),
):
    if not state.settings.auth_token:
        return _state_payload(state, request)

    if not state.login_limiter.allow(client_key(request)):
        raise HTTPException(status_code=429, detail="Too many login attempts. Try again shortly.")
    if not hmac.compare_digest(payload.token, state.settings.auth_token):
        raise HTTPException(status_code=401, detail="Invalid token.")

    response.set_cookie(
        COOKIE_NAME,
        payload.token,
        max_age=8 * 3600,
        httponly=True,
        samesite="lax",
        secure=state.settings.environment == "production",
        path="/",
    )
    # The cookie is not in ``request.cookies`` yet (it is being set now).
    return _state_payload(state, request, authenticated=True)


@router.delete("/session")
def delete_session(response: Response, state: AppState = Depends(get_state)):
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"required": bool(state.settings.auth_token), "authenticated": not state.settings.auth_token}
