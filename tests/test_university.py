"""Personal university: sign-in, codes, sessions and private progress."""

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.university import auth
from backend.university.storage import FileStore, set_store

OWNER = "owner@example.com"
ALIAS = "owner.alt@example.com"
PASSWORD = "correct horse battery"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("UNIVERSITY_EMAIL", OWNER)
    monkeypatch.setenv("UNIVERSITY_EMAIL_ALIASES", ALIAS)
    monkeypatch.setenv("UNIVERSITY_DEV_CODES", "1")
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    monkeypatch.delenv("UNIVERSITY_SESSION_SECRET", raising=False)
    monkeypatch.delenv("UNIVERSITY_CODE_TO", raising=False)
    set_store(FileStore(tmp_path))
    auth._DEV_OUTBOX.clear()
    with TestClient(app) as c:
        yield c
    set_store(None)


def _code(client, email=OWNER):
    assert client.post("/api/university/request-code", json={"email": email}).status_code == 200
    return auth._DEV_OUTBOX[-1]


def _set_up(client):
    code = _code(client)
    r = client.post("/api/university/set-password", json={"email": OWNER, "code": code, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return r


def test_everything_private_is_locked_before_sign_in(client):
    for path in ["/api/university/content", "/api/university/progress", "/api/university/video/f1"]:
        assert client.get(path).status_code == 401
    assert client.put("/api/university/progress", json={"state": {}}).status_code == 401
    status = client.get("/api/university/status").json()
    assert status == {"configured": True, "has_password": False, "signed_in": False, "code_goes_to": "ow**r@example.com"}


def test_there_is_no_default_password(client):
    r = client.post("/api/university/login", json={"email": OWNER, "password": ""})
    assert r.status_code == 401


def test_first_password_needs_an_emailed_code(client):
    r = client.post("/api/university/set-password", json={"email": OWNER, "code": "000000", "password": PASSWORD})
    assert r.status_code == 400
    _set_up(client)
    assert client.get("/api/university/status").json()["signed_in"] is True
    data = client.get("/api/university/content").json()
    assert data["name"] == "Ali Hashmi Personal University"
    assert sum(len(t["lessons"]) for t in data["tracks"]) >= 26


def test_other_emails_get_no_code_and_cannot_sign_in(client):
    r = client.post("/api/university/request-code", json={"email": "someone@else.com"})
    assert r.status_code == 200  # same answer, so the page never confirms the owner
    assert auth._DEV_OUTBOX == []
    _set_up(client)
    client.post("/api/university/logout")
    assert client.post("/api/university/login", json={"email": "someone@else.com", "password": PASSWORD}).status_code == 401


def test_alias_spelling_is_the_same_account(client):
    _set_up(client)
    client.post("/api/university/logout")
    assert client.post("/api/university/login", json={"email": ALIAS.upper(), "password": PASSWORD}).status_code == 200


def test_codes_expire_after_five_wrong_tries_and_work_once(client):
    code = _code(client)
    for _ in range(auth.CODE_TRIES):
        bad = "111111" if code != "111111" else "222222"
        assert client.post("/api/university/set-password", json={"email": OWNER, "code": bad, "password": PASSWORD}).status_code == 400
    r = client.post("/api/university/set-password", json={"email": OWNER, "code": code, "password": PASSWORD})
    assert r.status_code == 400 and "expired" in r.json()["detail"]


def test_code_requests_are_rate_limited(client):
    _code(client)
    r = client.post("/api/university/request-code", json={"email": OWNER})
    assert r.status_code == 429


def test_short_passwords_are_refused(client):
    code = _code(client)
    r = client.post("/api/university/set-password", json={"email": OWNER, "code": code, "password": "short"})
    assert r.status_code == 400


def test_wrong_passwords_lock_sign_in(client):
    _set_up(client)
    client.post("/api/university/logout")
    for _ in range(auth.LOGIN_TRIES):
        assert client.post("/api/university/login", json={"email": OWNER, "password": "wrong password!!"}).status_code == 401
    r = client.post("/api/university/login", json={"email": OWNER, "password": PASSWORD})
    assert r.status_code == 429


def test_reset_signs_out_old_sessions(client, monkeypatch):
    _set_up(client)
    old_cookie = client.cookies.get(auth.COOKIE)
    # a reset a minute later from another device
    monkeypatch.setattr(auth, "CODE_GAP", 0)
    code = _code(client)
    client.post("/api/university/set-password", json={"email": OWNER, "code": code, "password": "a brand new passphrase"})
    client.cookies.clear()
    client.cookies.set(auth.COOKIE, old_cookie)
    assert client.get("/api/university/content").status_code == 401


def test_tampered_session_is_refused(client):
    _set_up(client)
    token = client.cookies.get(auth.COOKIE)
    body, sig = token.split(".")
    client.cookies.clear()
    client.cookies.set(auth.COOKIE, body + "." + sig[:-2] + ("AA" if sig[-2:] != "AA" else "BB"))
    assert client.get("/api/university/progress").status_code == 401


def test_progress_round_trip_is_private(client):
    _set_up(client)
    state = {"completed": {"f1": 1}, "notes": {"f1": "break even = 1 minus discount"}, "updated": 5}
    assert client.put("/api/university/progress", json={"state": state}).status_code == 200
    assert client.get("/api/university/progress").json()["state"] == state
    client.post("/api/university/logout")
    assert client.get("/api/university/progress").status_code == 401


def test_writes_from_another_site_are_refused(client):
    _set_up(client)
    r = client.put("/api/university/progress", json={"state": {}}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


def test_not_configured_means_nobody_signs_in(client, monkeypatch):
    monkeypatch.delenv("UNIVERSITY_EMAIL")
    assert client.get("/api/university/status").json()["configured"] is False
    assert client.post("/api/university/request-code", json={"email": OWNER}).status_code == 503


def test_video_ranges_are_capped(client, tmp_path, monkeypatch):
    from backend.routes import university as routes

    folder = tmp_path / "videos"
    folder.mkdir()
    (folder / "zz1.mp4").write_bytes(b"x" * (routes.CHUNK + 10))
    monkeypatch.setattr(routes, "VIDEO_DIR", folder)
    _set_up(client)
    r = client.get("/api/university/video/zz1", headers={"Range": "bytes=0-"})
    assert r.status_code == 206
    assert len(r.content) == routes.CHUNK
    assert r.headers["content-range"] == f"bytes 0-{routes.CHUNK - 1}/{routes.CHUNK + 10}"
    r = client.get("/api/university/video/zz1", headers={"Range": f"bytes={routes.CHUNK}-"})
    assert len(r.content) == 10
    assert client.get("/api/university/video/..%2Fsecret").status_code == 404


def test_university_page_is_only_a_shell(client):
    html = client.get("/university/").text
    assert "Ali Hashmi Personal University" in html
    assert "lessons" not in html.lower()


def test_posters_captions_and_chapters_are_private(client, tmp_path, monkeypatch):
    import json

    from backend.routes import university as routes

    folder = tmp_path / "videos"
    folder.mkdir()
    (folder / "f1.mp4").write_bytes(b"x" * 10)
    (folder / "f1.jpg").write_bytes(b"\xff\xd8poster")
    (folder / "f1.vtt").write_text("WEBVTT\n\n00:00.000 --> 00:01.000\nHello\n", "utf-8")
    (folder / "f1.json").write_text(json.dumps({
        "transcript": ["Hello"], "seconds": 90,
        "chapters": [{"t": 0, "title": "Start"}], "takeaways": ["One idea"],
        "cases": [{"company": "Example Co", "year": "2024", "facts": ["A fact"], "source": "Example filing", "url": "https://example.com/filing", "t": 30}],
    }), "utf-8")
    monkeypatch.setattr(routes, "VIDEO_DIR", folder)
    routes._content.cache_clear()
    for path in ["/api/university/poster/f1", "/api/university/captions/f1"]:
        assert client.get(path).status_code == 401
    _set_up(client)
    r = client.get("/api/university/poster/f1")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    assert client.get("/api/university/captions/f1").text.startswith("WEBVTT")
    assert client.get("/api/university/poster/..%2Fx").status_code == 404
    lesson = next(l for t in client.get("/api/university/content").json()["tracks"] for l in t["lessons"] if l["id"] == "f1")
    assert lesson["video"] is True and lesson["video_minutes"] == 1.5
    assert lesson["chapters"] == [{"t": 0, "title": "Start"}]
    assert lesson["takeaways"] == ["One idea"]
    assert lesson["cases"][0]["company"] == "Example Co"
    routes._content.cache_clear()


def test_sign_in_with_a_code(client):
    code = _code(client)
    assert client.post("/api/university/login-code", json={"email": OWNER, "code": code}).status_code == 200
    assert client.get("/api/university/status").json() | {"code_goes_to": ""} == {"configured": True, "has_password": False, "signed_in": True, "code_goes_to": ""}
    client.post("/api/university/logout")
    store = auth.get_store()
    record = store.get("codes") or {}
    record["sent"] = []
    store.put("codes", record)
    _set_up(client)
    client.post("/api/university/logout")
    assert client.get("/api/university/status").json()["signed_in"] is False
    auth._DEV_OUTBOX.clear()
    store = auth.get_store()
    record = store.get("codes") or {}
    record["sent"] = []  # skip the one-a-minute limit for the test
    store.put("codes", record)
    code = _code(client)
    assert client.post("/api/university/login-code", json={"email": "someone@else.com", "code": code}).status_code == 400
    assert client.post("/api/university/login-code", json={"email": OWNER, "code": "000000"}).status_code == 400
    r = client.post("/api/university/login-code", json={"email": OWNER, "code": code})
    assert r.status_code == 200
    assert client.get("/api/university/status").json()["signed_in"] is True
    client.post("/api/university/logout")
    assert client.post("/api/university/login-code", json={"email": OWNER, "code": code}).status_code == 400  # works once
    assert client.post("/api/university/login", json={"email": OWNER, "password": PASSWORD}).status_code == 200  # password unchanged


def test_every_lesson_video_cites_a_real_company_case():
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    data = json.loads((root / "university" / "content" / "university.json").read_text("utf-8"))
    for track in data["tracks"]:
        for lesson in track["lessons"]:
            meta = root / "university" / "videos" / f"{lesson['id']}.json"
            assert meta.is_file(), lesson["id"]
            info = json.loads(meta.read_text("utf-8"))
            assert info["cases"], f"{lesson['id']} has no company case"
            for case in info["cases"]:
                assert case["company"] and case["source"], lesson["id"]
                assert case["url"].startswith("https://"), lesson["id"]
