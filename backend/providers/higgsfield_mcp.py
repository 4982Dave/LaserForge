"""Higgsfield ueber den MCP-Endpunkt (Anmeldung mit dem Higgsfield-Konto per OAuth, kein API-Key).

Ablauf: OAuth im Browser (Token im Windows-Tresor) -> Tool `generate_image_batch`
-> `jobs_wait` pollen -> Ergebnis-URLs herunterladen.

HINWEIS: Die Antwortformate der Tools sind nicht offiziell dokumentiert; die Auswertung
(_payload/_find_jobs/_job_results) ist deshalb bewusst tolerant. Noch nicht live getestet.
"""
from __future__ import annotations

import asyncio
import json
import re
import threading
import time
import webbrowser
from contextlib import asynccontextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

import httpx

from .higgsfield import HiggsfieldError

MCP_URL = "https://mcp.higgsfield.ai/mcp"
CALLBACK_PORT = 8767
REDIRECT_URI = f"http://127.0.0.1:{CALLBACK_PORT}/callback"
TERMINAL = {"completed", "failed", "nsfw", "canceled", "cancelled", "ip_detected"}
UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
TOK, CLI = "higgsfield_mcp_tokens", "higgsfield_mcp_client"


# ----------------------------------------------------------------- Hilfen
def _payload(result) -> object:
    """Tool-Ergebnis -> JSON-Objekt (structuredContent bevorzugt, sonst Text als JSON, sonst {'text': ..})."""
    sc = getattr(result, "structured_content", None) or getattr(result, "structuredContent", None)
    if sc:
        return sc
    texts = [c.text for c in (result.content or []) if getattr(c, "type", "") == "text"]
    joined = "\n".join(texts)
    try:
        return json.loads(joined)
    except Exception:
        return {"text": joined}


def _walk(o):
    yield o
    if isinstance(o, dict):
        for v in o.values():
            yield from _walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v)


def _find_jobs(payload) -> list[str]:
    ids: list[str] = []
    for n in _walk(payload):
        if isinstance(n, dict):
            for k in ("job_id", "id"):
                v = n.get(k)
                if isinstance(v, str) and UUID_RE.match(v) and v not in ids:
                    ids.append(v)
                    break
    return ids


def _urls(node) -> list[str]:
    out = []
    for n in _walk(node):
        if isinstance(n, dict):
            for k, v in n.items():
                if isinstance(v, str) and v.startswith("http") and "url" in k.lower() and v not in out:
                    out.append(v)
    return out


def _job_results(payload) -> tuple[bool, dict[str, dict]]:
    """-> (alle terminal?, {job_id: {status, urls, error}})"""
    jobs: dict[str, dict] = {}
    for n in _walk(payload):
        if isinstance(n, dict):
            jid = n.get("job_id") or n.get("id")
            st = n.get("status")
            if isinstance(jid, str) and UUID_RE.match(jid) and isinstance(st, str):
                jobs[jid] = {"status": st.lower(), "urls": _urls(n), "error": n.get("error")}
    flag = payload.get("all_terminal") if isinstance(payload, dict) else None
    done = bool(flag) if flag is not None else (bool(jobs) and all(j["status"] in TERMINAL for j in jobs.values()))
    return done, jobs


def _credits(payload) -> float | None:
    for n in _walk(payload):
        if isinstance(n, dict):
            for k in ("credits", "credit_cost", "cost", "total_credits"):
                v = n.get(k)
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    return float(v)
    return None


def _guard(payload, what: str):
    """Bricht verstaendlich ab, wenn der Server eine Entscheidung oder Zahlung verlangt."""
    text = json.dumps(payload, ensure_ascii=False)
    if isinstance(payload, dict) and "unlim_choice" in payload:
        raise HiggsfieldError("Higgsfield fragt, womit bezahlt wird (Gratis-Kontingent oder Credits). "
                              "Bitte unter ⚙ Einstellungen „Bezahlung“ festlegen.")
    if "Recovery:" in text or "out of credits" in text.lower():
        raise HiggsfieldError(f"Higgsfield: Guthaben/Limit erreicht ({what}). Siehe Abo und Credits bei Higgsfield.")


# ------------------------------------------------------------ OAuth-Teile
class KeyringStorage:
    """Speichert OAuth-Token und Client-Registrierung im Windows-Tresor."""

    def __init__(self, store):
        self.s = store

    async def get_tokens(self):
        from mcp.shared.auth import OAuthToken
        raw = self.s.get(TOK)
        return OAuthToken.model_validate_json(raw) if raw else None

    async def set_tokens(self, tokens) -> None:
        self.s.put(TOK, tokens.model_dump_json(exclude_none=True))

    async def get_client_info(self):
        from mcp.shared.auth import OAuthClientInformationFull
        raw = self.s.get(CLI)
        return OAuthClientInformationFull.model_validate_json(raw) if raw else None

    async def set_client_info(self, info) -> None:
        self.s.put(CLI, info.model_dump_json(exclude_none=True))


def _callback_server(box: dict) -> HTTPServer:
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            q = parse_qs(urlparse(self.path).query)
            if urlparse(self.path).path == "/callback":
                box["code"] = (q.get("code") or [None])[0]
                box["state"] = (q.get("state") or [None])[0]
                box["error"] = (q.get("error") or [None])[0]
                self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.end_headers()
                self.wfile.write("<h3>LaserForge: Anmeldung abgeschlossen. Du kannst dieses Fenster schließen.</h3>".encode())
            else:
                self.send_response(404); self.end_headers()

        def log_message(self, *a):
            pass

    return HTTPServer(("127.0.0.1", CALLBACK_PORT), H)


def _oauth_provider(store, interactive: bool):
    from mcp.client.auth import OAuthClientProvider
    from mcp.shared.auth import AuthorizationCodeResult, OAuthClientMetadata

    meta = OAuthClientMetadata(client_name="LaserForge", redirect_uris=[REDIRECT_URI],
                               grant_types=["authorization_code", "refresh_token"],
                               response_types=["code"], token_endpoint_auth_method="none")
    box: dict = {}

    async def redirect(url: str) -> None:
        if not interactive:
            raise HiggsfieldError("Higgsfield: nicht angemeldet. Bitte unter ⚙ Einstellungen anmelden.")
        srv = _callback_server(box)
        box["srv"] = srv
        threading.Thread(target=srv.handle_request, daemon=True).start()
        webbrowser.open(url)

    async def callback() -> AuthorizationCodeResult:
        t0 = time.monotonic()
        while time.monotonic() - t0 < 240:
            if box.get("code") or box.get("error"):
                break
            await asyncio.sleep(0.3)
        srv = box.get("srv")
        if srv:
            srv.server_close()
        if box.get("error") or not box.get("code"):
            raise HiggsfieldError(f"Higgsfield-Anmeldung abgebrochen oder abgelaufen ({box.get('error') or 'Zeitüberschreitung'}).")
        return AuthorizationCodeResult(code=box["code"], state=box.get("state"))

    return OAuthClientProvider(MCP_URL, meta, KeyringStorage(store), redirect, callback)


# ---------------------------------------------------------------- Client
class McpClient:
    """Gleiche Schnittstelle wie higgsfield.Client (estimate/generate), aber ueber MCP."""

    def __init__(self, store, *, use_unlim: bool | None = None, session_factory=None,
                 download_transport: httpx.BaseTransport | None = None, interactive: bool = False):
        self.store, self.use_unlim, self.interactive = store, use_unlim, interactive
        self._factory = session_factory or self._real_session
        self._dl = httpx.Client(timeout=120, follow_redirects=True, transport=download_transport)

    @asynccontextmanager
    async def _real_session(self):
        import httpx2
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client
        auth = _oauth_provider(self.store, self.interactive)
        async with httpx2.AsyncClient(auth=auth, timeout=httpx2.Timeout(60, read=300)) as http:
            async with streamable_http_client(MCP_URL, http_client=http) as streams:
                read, write = streams[0], streams[1]
                async with ClientSession(read, write) as s:
                    await s.initialize()
                    yield s

    def _run(self, coro_fn):
        async def main():
            async with self._factory() as s:
                return await coro_fn(s)
        try:
            return asyncio.run(main())
        except HiggsfieldError:
            raise
        except BaseExceptionGroup as eg:  # anyio-TaskGroup verpackt unsere Fehler
            def leaves(g):
                for x in g.exceptions:
                    yield from leaves(x) if isinstance(x, BaseExceptionGroup) else [x]
            errs = list(leaves(eg))
            inner = next((x for x in errs if isinstance(x, HiggsfieldError)), None)
            if inner:
                raise inner from None
            raise HiggsfieldError(f"Higgsfield (MCP) Fehler: {str(errs[0])[:250]}") from eg
        except Exception as e:  # SDK-/Netzwerkfehler verstaendlich melden
            msg = str(e) or e.__class__.__name__
            raise HiggsfieldError(f"Higgsfield (MCP) nicht erreichbar oder Anmeldung fehlgeschlagen: {msg[:250]}") from e

    def _params(self, body: dict, count: int = 1) -> dict:
        p = {"model": "auto", "prompt": body["prompt"], "aspect_ratio": body.get("aspect_ratio"), "count": count}
        if self.use_unlim is not None:
            p["use_unlim"] = self.use_unlim
        return {k: v for k, v in p.items() if v is not None}

    # -- Anmeldung -------------------------------------------------------
    def login(self) -> int:
        """Oeffnet den Browser, schliesst die OAuth-Anmeldung ab; gibt die Zahl der Tools zurueck."""
        self.interactive = True

        async def go(s):
            return len((await s.list_tools()).tools)
        return self._run(go)

    # -- Kosten (Credits) ------------------------------------------------
    def estimate(self, model: str, body: dict) -> float | None:
        async def go(s):
            r = await s.call_tool("estimate_image_cost", {"params": self._params(body, body.get("num_images", 1))})
            return _credits(_payload(r))
        try:
            return self._run(go)
        except HiggsfieldError:
            return None

    # -- Generieren ------------------------------------------------------
    def generate(self, model: str, body: dict, timeout: float = 300.0) -> list[bytes]:
        n = max(1, min(4, int(body.get("num_images", 1))))

        async def go(s):
            reqs = [{"index": i, "params": self._params(body)} for i in range(n)]
            sub = _payload(await s.call_tool("generate_image_batch", {"requests": reqs}))
            _guard(sub, "Absenden")
            ids = _find_jobs(sub)
            if not ids:
                raise HiggsfieldError(f"Higgsfield nahm den Auftrag nicht an: {json.dumps(sub, ensure_ascii=False)[:300]}")
            t0, res = time.monotonic(), {}
            while True:
                w = _payload(await s.call_tool("jobs_wait", {
                    "jobs": [{"index": i, "job_id": j} for i, j in enumerate(ids)], "timeout_seconds": 15}))
                done, res = _job_results(w)
                if done:
                    return res
                if time.monotonic() - t0 > timeout:
                    raise HiggsfieldError("Higgsfield: Zeitüberschreitung beim Warten auf das Bild.")
                await asyncio.sleep(1)

        res = self._run(go)
        urls, errors = [], []
        for j in res.values():
            if j["status"] == "completed":
                urls += j["urls"][:1]
            else:
                errors.append(f"{j['status']}{': ' + str(j['error']) if j.get('error') else ''}")
        if not urls:
            raise HiggsfieldError("Higgsfield: kein Bild erhalten (" + "; ".join(errors or ["keine URL im Ergebnis"]) + "). Nicht berechnet.")
        return [self._download(u) for u in urls]

    def _download(self, url: str) -> bytes:
        try:
            r = self._dl.get(url)  # eigener Client ohne Token
        except httpx.HTTPError as e:
            raise HiggsfieldError(f"Bild-Download fehlgeschlagen: {e}") from e
        if r.status_code != 200:
            raise HiggsfieldError(f"Bild-Download fehlgeschlagen ({r.status_code}).")
        return r.content
