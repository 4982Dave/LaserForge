"""Higgsfield-API-Client (nach docs.higgsfield.ai).

Auth:   Authorization: Key <KEY_ID>:<KEY_SECRET>   (nur serverseitig!)
Ablauf: POST <Modellpfad> -> {request_id, status_url} -> status_url pollen
        -> bei "completed": images[].url herunterladen.
Abrechnung: USD-Guthaben, nur erfolgreiche Auftraege kosten (failed/nsfw werden erstattet).
"""
from __future__ import annotations

import random
import time
import uuid

import httpx

BASE = "https://api.higgsfield.ai"
DEFAULT_MODEL = "higgsfield-ai/soul/standard"
# Laut OpenAPI-Spec fuer soul/standard erlaubt:
ASPECTS = {"1:1": 1.0, "4:3": 4 / 3, "3:4": 3 / 4, "3:2": 3 / 2, "2:3": 2 / 3, "5:4": 5 / 4,
           "4:5": 4 / 5, "16:9": 16 / 9, "9:16": 9 / 16, "21:9": 21 / 9}
TERMINAL = {"completed", "failed", "nsfw", "canceled"}


class HiggsfieldError(Exception):
    pass


def nearest_aspect(width: float, height: float) -> str:
    r = width / height
    return min(ASPECTS, key=lambda k: abs(ASPECTS[k] - r))


class Client:
    def __init__(self, key_id: str, key_secret: str, *, transport: httpx.BaseTransport | None = None,
                 sleep=time.sleep):
        self._http = httpx.Client(
            base_url=BASE, timeout=60, transport=transport,
            headers={"Authorization": f"Key {key_id}:{key_secret}"})
        self._dl = httpx.Client(timeout=120, follow_redirects=True, transport=transport)
        self._sleep = sleep

    # -- Hilfen -----------------------------------------------------------
    @staticmethod
    def _fail(r: httpx.Response) -> HiggsfieldError:
        try:
            detail = r.json().get("detail") or r.text
        except Exception:
            detail = r.text
        if r.status_code == 401:
            return HiggsfieldError("Higgsfield: Zugangsdaten ungültig (Key-ID/Secret prüfen).")
        if r.status_code in (402, 403):
            return HiggsfieldError(f"Higgsfield: Guthaben oder Berechtigung fehlt ({detail}).")
        if r.status_code in (404, 423, 503):
            return HiggsfieldError(f"Higgsfield: Modell für diesen Account nicht verfügbar ({r.status_code}).")
        if r.status_code == 422:
            return HiggsfieldError(f"Higgsfield: Parameter abgelehnt ({detail}).")
        return HiggsfieldError(f"Higgsfield-Fehler {r.status_code}: {str(detail)[:300]}")

    # -- API ---------------------------------------------------------------
    def estimate(self, model: str, body: dict) -> float | None:
        """Kostenschaetzung in USD, oder None wenn nicht verfuegbar."""
        try:
            r = self._http.post(f"/estimate/{model}", json=body)
            if r.status_code != 200:
                return None
            return float(r.json()["usd"])
        except Exception:
            return None

    def submit(self, model: str, body: dict) -> dict:
        try:
            r = self._http.post(f"/{model}", json=body, headers={"Idempotency-Key": str(uuid.uuid4())})
        except httpx.HTTPError as e:
            raise HiggsfieldError(f"Higgsfield nicht erreichbar: {e}") from e
        if r.status_code >= 400:
            raise self._fail(r)
        return r.json()

    def wait(self, status_url: str, timeout: float = 240.0) -> dict:
        """Pollt mit Backoff 2 s -> 10 s (wie in der Doku empfohlen)."""
        delay, t0 = 2.0, time.monotonic()
        while True:
            try:
                r = self._http.get(status_url)
            except httpx.HTTPError:
                r = None
            if r is not None:
                if r.status_code == 200:
                    j = r.json()
                    if j.get("status") in TERMINAL:
                        return j
                elif r.status_code in (401, 404):
                    raise self._fail(r)
            if time.monotonic() - t0 > timeout:
                raise HiggsfieldError("Higgsfield: Zeitüberschreitung beim Warten auf das Bild.")
            self._sleep(delay + random.uniform(0, 0.5))
            delay = min(delay * 1.5, 10.0)

    def download(self, url: str) -> bytes:
        # Eigener Client OHNE Authorization-Header: das Secret darf nie zum CDN gelangen.
        try:
            r = self._dl.get(url)
        except httpx.HTTPError as e:
            raise HiggsfieldError(f"Bild-Download fehlgeschlagen: {e}") from e
        if r.status_code != 200:
            raise HiggsfieldError(f"Bild-Download fehlgeschlagen ({r.status_code}).")
        return r.content

    def generate(self, model: str, body: dict) -> list[bytes]:
        """Ganzer Ablauf -> Liste von Bilddaten."""
        job = self.submit(model, body)
        res = self.wait(job["status_url"])
        st = res.get("status")
        if st == "nsfw":
            raise HiggsfieldError("Higgsfield hat den Auftrag per Moderation abgelehnt (nicht berechnet).")
        if st == "failed":
            raise HiggsfieldError(f"Higgsfield: Generierung fehlgeschlagen ({res.get('error') or 'unbekannt'}). Nicht berechnet.")
        if st == "canceled":
            raise HiggsfieldError("Higgsfield: Auftrag wurde abgebrochen.")
        urls = [i["url"] for i in res.get("images", []) if i.get("url")]
        if not urls:
            raise HiggsfieldError("Higgsfield lieferte kein Bild.")
        return [self.download(u) for u in urls]
