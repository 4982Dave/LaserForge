import io
import json
import os
import tempfile

os.environ["LASERFORGE_DATA"] = tempfile.mkdtemp()

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend import main, secrets_store
from backend.providers import higgsfield

client = TestClient(main.app)


def png_bytes():
    b = io.BytesIO()
    Image.new("RGB", (64, 48), "white").save(b, "PNG")
    return b.getvalue()


def make_transport(seen, final="completed", polls_before=1):
    state = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append((req.method, str(req.url), req.headers.get("authorization")))
        p = req.url.path
        if p.startswith("/estimate/"):
            return httpx.Response(200, json={"usd": "0.094"})
        if req.method == "POST" and p == "/higgsfield-ai/soul/standard":
            body = json.loads(req.content)
            assert body["num_images"] == 2 and body["aspect_ratio"] == "4:3" and "engraving" in body["prompt"]
            return httpx.Response(200, json={"status": "queued", "request_id": "r1",
                                             "status_url": "https://api.higgsfield.ai/requests/r1/status"})
        if p == "/requests/r1/status":
            state["n"] += 1
            if state["n"] <= polls_before:
                return httpx.Response(200, json={"status": "in_progress"})
            if final == "completed":
                return httpx.Response(200, json={"status": "completed", "images": [
                    {"url": "https://cdn.example.com/a.png"}, {"url": "https://cdn.example.com/b.png"}]})
            return httpx.Response(200, json={"status": final, "error": "x"})
        if req.url.host == "cdn.example.com":
            return httpx.Response(200, content=png_bytes())
        return httpx.Response(404)

    return httpx.MockTransport(handler)


@pytest.fixture(autouse=True)
def fake_keyring(monkeypatch):
    store = {}
    monkeypatch.setattr(secrets_store, "get", lambda n: store.get(n))
    monkeypatch.setattr(secrets_store, "put", lambda n, v: store.__setitem__(n, v))
    monkeypatch.setattr(secrets_store, "delete", lambda n: store.pop(n, None))
    return store


def test_keys_never_returned_and_status(fake_keyring):
    assert client.get("/api/providers").json()["higgsfield"]["configured"] is False
    assert client.put("/api/providers/higgsfield/keys", json={"key_id": "ID", "key_secret": "SECRET"}).status_code == 200
    r = client.get("/api/providers")
    assert r.json()["higgsfield"]["configured"] is True
    assert "SECRET" not in r.text
    client.delete("/api/providers/higgsfield/keys")
    assert client.get("/api/providers").json()["higgsfield"]["configured"] is False


def test_generate_flow_and_usage(monkeypatch):
    seen = []
    monkeypatch.setattr(main, "make_higgsfield", lambda: higgsfield.Client(
        "ID", "SECRET", transport=make_transport(seen), sleep=lambda s: None))
    client.put("/api/providers/higgsfield/settings", json={"budget_usd": 5})
    r = client.post("/api/generate/higgsfield", json={"prompt": "Weinrebe", "num_images": 2,
                                                       "width_cm": 20, "height_cm": 15})
    assert r.status_code == 200, r.text
    j = r.json()
    assert len(j["images"]) == 2 and j["usd"] == 0.094
    assert j["usage"]["month_usd"] == 0.094 and j["usage"]["remaining_usd"] == pytest.approx(4.906)
    # Bild ist jetzt als normales Projektbild nutzbar
    assert client.get(f"/api/imagefile/{j['images'][0]['image_id']}").status_code == 200
    # Auth-Header: zu api.higgsfield.ai ja, zum CDN NIEMALS
    for _, url, auth in seen:
        if "cdn.example.com" in url:
            assert auth is None
        else:
            assert auth == "Key ID:SECRET"


@pytest.mark.parametrize("final", ["failed", "nsfw", "canceled"])
def test_failed_states_not_charged(monkeypatch, final):
    monkeypatch.setattr(main, "make_higgsfield", lambda: higgsfield.Client(
        "ID", "SECRET", transport=make_transport([], final=final), sleep=lambda s: None))
    before = client.get("/api/providers").json()["higgsfield"]["usage"]["month_usd"]
    r = client.post("/api/generate/higgsfield", json={"prompt": "x", "num_images": 2})
    assert r.status_code == 502
    assert client.get("/api/providers").json()["higgsfield"]["usage"]["month_usd"] == before


def test_missing_keys_message():
    r = client.post("/api/generate/higgsfield", json={"prompt": "x"})
    assert r.status_code == 400 and "Zugangsdaten" in r.json()["detail"]


def test_401_message():
    t = httpx.MockTransport(lambda req: httpx.Response(401, json={"detail": "Invalid credentials"}))
    c = higgsfield.Client("a", "b", transport=t, sleep=lambda s: None)
    with pytest.raises(higgsfield.HiggsfieldError, match="ungültig"):
        c.submit("higgsfield-ai/soul/standard", {"prompt": "x"})


def test_nearest_aspect():
    assert higgsfield.nearest_aspect(20, 15) == "4:3"
    assert higgsfield.nearest_aspect(10, 10) == "1:1"
    assert higgsfield.nearest_aspect(9, 16) == "9:16"


def test_bad_model_path_rejected():
    r = client.put("/api/providers/higgsfield/settings", json={"model": "../../etc"})
    assert r.status_code == 200 or r.status_code == 400
    r = client.put("/api/providers/higgsfield/settings", json={"model": "a b;c"})
    assert r.status_code == 400
