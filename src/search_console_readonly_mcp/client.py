"""The only place that talks to Google. Every endpoint used here is read-only."""
import time
from urllib.parse import quote

import httpx

from .auth import SearchConsoleError, access_token, resolve_account

BASE = "https://searchconsole.googleapis.com"
RETRY_STATUS = {429, 500, 502, 503, 504}
ATTEMPTS = 4
PAGE = 25_000  # Google's maximum rows per request

http = httpx.Client(base_url=BASE, timeout=60)
sleep = time.sleep


def _delay(attempt: int, response: httpx.Response | None) -> float:
    after = response.headers.get("retry-after", "") if response is not None else ""
    return min(float(after), 30.0) if after.isdigit() else float(2**attempt)


def _request(account: str, method: str, path: str, body: dict | None = None) -> dict:
    headers = {"Authorization": f"Bearer {access_token(resolve_account(account))}"}
    for attempt in range(ATTEMPTS):
        last = attempt == ATTEMPTS - 1
        try:
            r = http.request(method, path, headers=headers, json=body)
        except httpx.TransportError as e:
            if last:
                raise SearchConsoleError(f"Could not reach Google Search Console: {e}") from e
            sleep(_delay(attempt, None))
            continue
        if r.status_code in RETRY_STATUS and not last:
            sleep(_delay(attempt, r))
            continue
        if r.is_error:
            try:
                message = r.json()["error"]["message"]
            except (ValueError, KeyError, TypeError):
                message = r.text[:300]
            raise SearchConsoleError(f"Google Search Console returned {r.status_code}: {message}")
        return r.json()
    raise AssertionError("unreachable")


def sites(account: str) -> list[dict]:
    return _request(account, "GET", "/webmasters/v3/sites").get("siteEntry", [])


def query(account: str, site: str, body: dict) -> list[dict]:
    path = f"/webmasters/v3/sites/{quote(site, safe='')}/searchAnalytics/query"
    return _request(account, "POST", path, body).get("rows", [])


def query_all(account: str, site: str, body: dict, max_rows: int = 100_000) -> tuple[list[dict], bool]:
    """Every row up to max_rows, and whether that limit cut the result short."""
    rows: list[dict] = []
    while len(rows) < max_rows:
        batch = query(account, site, {**body, "rowLimit": PAGE, "startRow": len(rows)})
        rows += batch
        if len(batch) < PAGE:
            return rows, False
    return rows, True


def inspect(account: str, site: str, url: str) -> dict:
    d = _request(account, "POST", "/v1/urlInspection/index:inspect", {"inspectionUrl": url, "siteUrl": site})
    return d.get("inspectionResult", {})
