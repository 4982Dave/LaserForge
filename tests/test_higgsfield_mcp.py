import io
import os
import tempfile
import uuid
from contextlib import asynccontextmanager

os.environ["LASERFORGE_DATA"] = tempfile.mkdtemp()

import httpx
import mcp
import pytest
from fastapi.testclient import TestClient
from mcp.server.mcpserver import MCPServer
from PIL import Image

from backend import main, secrets_store
from backend.providers import higgsfield
from backend.providers.higgsfield_mcp import McpClient

client = TestClient(main.app)


def png_bytes():
    b = io.BytesIO()
    Image.new("RGB", (64, 48), "white").save(b, "PNG")
    return b.getvalue()


def fake_server(calls, *, unlim_choice=False, final="completed"):
    srv = MCPServer("fake-higgsfield")
    jobs: list[str] = []

    @srv.tool()
    def generate_image_batch(requests: list[dict]) -> dict:
        calls.append(("batch", requests))
        if unlim_choice and "use_unlim" not in requests[0]["params"]:
            return {"unlim_choice": {"question": "womit zahlen?"}}
        out = []
        for r in requests:
            jid = str(uuid.uuid4()); jobs.append(jid)
            out.append({"index": r["index"], "job_id": jid})
        return {"jobs": out}

    @srv.tool()
    def jobs_wait(jobs: list[dict], timeout_seconds: int = 15) -> dict:
        calls.append(("wait", jobs))
        res = [{"index": j["index"], "job_id": j["job_id"], "status": final,
                **({"result_url": f"https://cdn.example.com/{j['index']}.png"} if final == "completed" else {"error": "x"})}
               for j in jobs]
        return {"all_terminal": True, "jobs": res}

    @srv.tool()
    def estimate_image_cost(params: dict) -> dict:
        calls.append(("estimate", params))
        return {"credits": 2.5 * params.get("count", 1)}

    @asynccontextmanager
    async def factory():
        async with mcp.Client(srv) as c:
            yield c
    return factory


def cdn():
    return httpx.MockTransport(lambda req: httpx.Response(200, content=png_bytes()))


@pytest.fixture(autouse=True)
def fake_keyring(monkeypatch):
    store = {}
    monkeypatch.setattr(secrets_store, "get", lambda n: store.get(n))
    monkeypatch.setattr(secrets_store, "put", lambda n, v: store.__setitem__(n, v))
    monkeypatch.setattr(secrets_store, "delete", lambda n: store.pop(n, None))
    return store


def test_generate_via_mcp():
    calls = []
    c = McpClient(secrets_store, session_factory=fake_server(calls), download_transport=cdn())
    blobs = c.generate("auto", {"prompt": "Rebe", "num_images": 2, "aspect_ratio": "4:3"})
    assert len(blobs) == 2
    batch = [x for k, x in calls if k == "batch"][0]
    assert len(batch) == 2 and batch[0]["params"]["model"] == "auto" and batch[0]["params"]["aspect_ratio"] == "4:3"
    assert c.estimate("auto", {"prompt": "x", "num_images": 2}) == 5.0


def test_unlim_choice_gives_clear_error_and_pay_setting():
    c = McpClient(secrets_store, session_factory=fake_server([], unlim_choice=True), download_transport=cdn())
    with pytest.raises(higgsfield.HiggsfieldError, match="Bezahlung"):
        c.generate("auto", {"prompt": "x", "num_images": 1})
    c2 = McpClient(secrets_store, use_unlim=False, session_factory=fake_server([], unlim_choice=True),
                   download_transport=cdn())
    assert len(c2.generate("auto", {"prompt": "x", "num_images": 1})) == 1


@pytest.mark.parametrize("final", ["failed", "nsfw"])
def test_failed_job(final):
    c = McpClient(secrets_store, session_factory=fake_server([], final=final), download_transport=cdn())
    with pytest.raises(higgsfield.HiggsfieldError, match="Nicht berechnet"):
        c.generate("auto", {"prompt": "x", "num_images": 1})


def test_endpoint_mcp_mode(monkeypatch, fake_keyring):
    assert client.put("/api/providers/higgsfield/settings", json={"mode": "mcp"}).status_code == 200
    j = client.get("/api/providers").json()["higgsfield"]
    assert j["mode"] == "mcp" and j["configured"] is False
    r = client.post("/api/generate/higgsfield", json={"prompt": "x"})
    assert r.status_code == 400
    fake_keyring[main.higgsfield_mcp.TOK] = "{}"  # "angemeldet"
    assert client.get("/api/providers").json()["higgsfield"]["configured"] is True
    monkeypatch.setattr(main, "make_higgsfield", lambda: McpClient(
        secrets_store, session_factory=fake_server([]), download_transport=cdn()))
    r = client.post("/api/generate/higgsfield", json={"prompt": "Weinrebe", "num_images": 2})
    assert r.status_code == 200, r.text
    assert len(r.json()["images"]) == 2 and r.json()["usd"] is None
    r = client.post("/api/generate/higgsfield", json={"prompt": "Weinrebe", "num_images": 2, "estimate_only": True})
    assert r.json()["credits"] == 5.0
    assert client.delete("/api/providers/higgsfield/mcp").status_code == 200
    assert client.get("/api/providers").json()["higgsfield"]["configured"] is False
    client.put("/api/providers/higgsfield/settings", json={"mode": "api"})
