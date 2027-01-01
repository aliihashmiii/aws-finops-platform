"""API for the Ali Hashmi Personal University (private, single owner).

Everything except the sign-in calls needs a valid session cookie.
"""

from __future__ import annotations

import json
import re
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from backend.university import auth
from backend.university.storage import get_store

router = APIRouter(prefix="/api/university", tags=["university"])

ROOT = Path(__file__).resolve().parents[2] / "university"
VIDEO_DIR = ROOT / "videos"
CHUNK = 2 * 1024 * 1024  # stay well under the serverless response limit
MAX_PROGRESS = 400_000
_LESSON_ID = re.compile(r"^[a-z0-9]{1,12}$")


class EmailIn(BaseModel):
    email: str = Field(max_length=200)


class SetPasswordIn(BaseModel):
    email: str = Field(max_length=200)
    code: str = Field(max_length=12)
    password: str = Field(max_length=200)


class LoginIn(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)


def auth_error_handler(request: Request, exc: auth.AuthError) -> JSONResponse:
    """Registered on the app so every AuthError becomes a clean JSON answer."""
    return JSONResponse({"detail": exc.message}, status_code=exc.status, headers={"Cache-Control": "no-store"})


def _same_origin(request: Request) -> None:
    """Reject writes sent from another site (a second guard next to SameSite)."""
    origin = request.headers.get("origin")
    if not origin:
        return
    host = request.headers.get("x-forwarded-host") or request.headers.get("host", "")
    if origin.split("://", 1)[-1].rstrip("/") != host:
        raise auth.AuthError(403, "Requests must come from the university page itself.")


def _set_cookie(request: Request, response: Response, token: str) -> None:
    secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.set_cookie(auth.COOKIE, token, max_age=auth.SESSION_DAYS * 86400, httponly=True, secure=secure, samesite="lax", path="/")


def require_session(request: Request) -> auth.Session:
    session = auth.read_session(request.cookies.get(auth.COOKIE))
    if session is None:
        raise auth.AuthError(401, "Please sign in.")
    return session


@router.get("/status")
async def status(request: Request) -> dict[str, Any]:
    signed_in = auth.read_session(request.cookies.get(auth.COOKIE)) is not None
    return {
        "configured": auth.configured(),
        "has_password": auth.has_password() if auth.configured() else False,
        "signed_in": signed_in,
        "code_goes_to": auth.mask(auth.code_recipient()) if auth.configured() else None,
    }


@router.post("/request-code")
async def request_code(body: EmailIn, request: Request) -> dict[str, Any]:
    _same_origin(request)
    return auth.request_code(body.email)


@router.post("/set-password")
async def set_password(body: SetPasswordIn, request: Request, response: Response) -> dict[str, Any]:
    _same_origin(request)
    token = auth.set_password(body.email, body.code, body.password)
    _set_cookie(request, response, token)
    return {"ok": True}


class CodeLoginIn(BaseModel):
    email: str = Field(max_length=320)
    code: str = Field(max_length=12)


@router.post("/login-code")
async def login_code(body: CodeLoginIn, request: Request, response: Response) -> dict[str, Any]:
    _same_origin(request)
    token = auth.login_with_code(body.email, body.code)
    _set_cookie(request, response, token)
    return {"ok": True}


@router.post("/login")
async def login(body: LoginIn, request: Request, response: Response) -> dict[str, Any]:
    _same_origin(request)
    token = auth.login(body.email, body.password)
    _set_cookie(request, response, token)
    return {"ok": True}


@router.post("/logout")
async def logout(response: Response) -> dict[str, Any]:
    response.delete_cookie(auth.COOKIE, path="/")
    return {"ok": True}


@lru_cache(maxsize=1)
def _content() -> dict[str, Any]:
    data = json.loads((ROOT / "content" / "university.json").read_text("utf-8"))
    videos = {p.stem for p in VIDEO_DIR.glob("*.mp4")} if VIDEO_DIR.exists() else set()
    for track in data["tracks"]:
        for lesson in track["lessons"]:
            lesson["video"] = lesson["id"] in videos
            extra = VIDEO_DIR / f"{lesson['id']}.json"
            if lesson["video"] and extra.is_file():
                info = json.loads(extra.read_text("utf-8"))
                lesson["transcript"] = info.get("transcript", [])
                lesson["video_minutes"] = round(info.get("seconds", 0) / 60, 1)
                lesson["chapters"] = info.get("chapters", [])
                lesson["takeaways"] = info.get("takeaways", [])
                lesson["cases"] = info.get("cases", [])
                lesson["terms"] = info.get("terms", [])
                lesson["mindmap"] = info.get("mindmap")
                lesson["roadmap"] = info.get("roadmap", [])
    return data


@router.get("/content")
async def content(request: Request, session: auth.Session = Depends(require_session)):
    return JSONResponse(_content(), headers={"Cache-Control": "private, no-store"})


@router.get("/progress")
async def get_progress(request: Request, session: auth.Session = Depends(require_session)):
    data = get_store().get("progress") or {}
    return JSONResponse({"state": data.get("state"), "updated": data.get("updated")}, headers={"Cache-Control": "private, no-store"})


@router.put("/progress")
async def put_progress(request: Request, session: auth.Session = Depends(require_session)):
    _same_origin(request)
    raw = await request.body()
    if len(raw) > MAX_PROGRESS:
        return JSONResponse({"detail": "Progress is too large to save."}, status_code=413)
    try:
        payload = json.loads(raw or b"{}")
    except json.JSONDecodeError:
        return JSONResponse({"detail": "Progress must be JSON."}, status_code=400)
    state = payload.get("state") if isinstance(payload, dict) else None
    if not isinstance(state, dict):
        return JSONResponse({"detail": "Progress must be an object."}, status_code=400)
    updated = int(time.time() * 1000)
    get_store().put("progress", {"state": state, "updated": updated})
    return {"ok": True, "updated": updated}


@router.get("/captions/{lesson_id}")
async def captions(lesson_id: str, session: auth.Session = Depends(require_session)):
    path = VIDEO_DIR / f"{lesson_id}.vtt"
    if not _LESSON_ID.match(lesson_id) or not path.is_file():
        return JSONResponse({"detail": "Not found."}, status_code=404)
    return Response(path.read_text("utf-8"), media_type="text/vtt", headers={"Cache-Control": "private, max-age=3600"})


@router.get("/poster/{lesson_id}")
async def poster(lesson_id: str, session: auth.Session = Depends(require_session)):
    path = VIDEO_DIR / f"{lesson_id}.jpg"
    if not _LESSON_ID.match(lesson_id) or not path.is_file():
        return JSONResponse({"detail": "Not found."}, status_code=404)
    return Response(path.read_bytes(), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


@router.get("/video/{lesson_id}")
async def video(lesson_id: str, request: Request, session: auth.Session = Depends(require_session)):
    if not _LESSON_ID.match(lesson_id):
        return JSONResponse({"detail": "Not found."}, status_code=404)
    path = VIDEO_DIR / f"{lesson_id}.mp4"
    if not path.is_file():
        return JSONResponse({"detail": "Not found."}, status_code=404)
    size = path.stat().st_size
    start, end = 0, size - 1
    header = request.headers.get("range", "")
    match = re.match(r"bytes=(\d*)-(\d*)$", header.strip())
    if match and (match.group(1) or match.group(2)):
        if match.group(1):
            start = int(match.group(1))
            end = int(match.group(2)) if match.group(2) else size - 1
        else:  # suffix range: the last N bytes
            start = max(0, size - int(match.group(2)))
        if start >= size:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
    end = min(end, size - 1, start + CHUNK - 1)
    with path.open("rb") as handle:
        handle.seek(start)
        data = handle.read(end - start + 1)
    partial = bool(match) or end < size - 1
    headers = {
        "Accept-Ranges": "bytes",
        "Content-Length": str(len(data)),
        "Cache-Control": "private, max-age=3600",
    }
    if partial:
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    return Response(data, status_code=206 if partial else 200, media_type="video/mp4", headers=headers)
