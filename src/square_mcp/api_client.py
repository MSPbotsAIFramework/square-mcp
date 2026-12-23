import asyncio
import base64
import binascii
import json
import time
from typing import Any

import httpx

from .config import DEFAULT_PRODUCTION_BASE_URL

DEFAULT_AUTH_HEADER = "X-Square-Access-Token"
DEFAULT_API_VERSION = "2024-07-17"

# Read-call retry policy (SOP §5): bounded attempts, backoff honoring
# Retry-After, single logical call kept well under the 120s hard cap.
_MAX_RETRY_ATTEMPTS = 3
_MAX_TOTAL_SECONDS = 100.0
_BACKOFF_BASE_SECONDS = 0.5
_BACKOFF_CAP_SECONDS = 10.0

_MAX_UPLOAD_BYTES = 15 * 1024 * 1024
_CONNECT_TIMEOUT = 5.0
_READ_TIMEOUT = 30.0


class SquareError(Exception):
    """A Square API failure already mapped to the SOP §4 error vocabulary."""

    def __init__(self, status_code: int, code: str, message: str, retryable: bool):
        self.status_code = status_code
        self.code = code
        self.message = message
        self.retryable = retryable
        super().__init__(f"Square API error {status_code} ({code}): {message}")


def _status_to_code(status_code: int) -> tuple[str, bool]:
    """Map an HTTP status from Square to the fixed (code, retryable) vocabulary."""
    if status_code in (401, 403):
        return "unauthorized", False
    if status_code == 404:
        return "not_found", False
    if status_code == 429:
        return "rate_limited", True
    if status_code >= 500:
        return "upstream_error", True
    # 400, 422, and any other unmapped 4xx are treated as a bad request.
    return "invalid_argument", False


def _extract_message(resp: httpx.Response) -> str:
    """Pull a human-readable message out of Square's error body shape.

    Square errors look like {"errors": [{"category", "code", "detail"}]}.
    Falls back to the raw text when the body does not match that shape.
    """
    try:
        body = resp.json()
    except Exception:
        return resp.text[:500]
    errors = body.get("errors") if isinstance(body, dict) else None
    if isinstance(errors, list) and errors:
        first = errors[0]
        detail = first.get("detail") or first.get("code") or str(first)
        return str(detail)[:500]
    return str(body)[:500]


class SquareClient:
    """Async httpx client wrapping the Square REST API.

    Accepts a raw access token and sends it as a Bearer token in the
    Authorization header on every API request. One client instance is scoped
    to a single request's token + environment (see server.get_client_from_context);
    it never reads a server-side stored credential.
    """

    def __init__(
        self,
        access_token: str,
        base_url: str = DEFAULT_PRODUCTION_BASE_URL,
        api_version: str = DEFAULT_API_VERSION,
    ):
        self._token = access_token
        self._base_url = base_url.rstrip("/")
        self._api_version = api_version

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._token}",
            "Square-Version": self._api_version,
            "Content-Type": "application/json",
        }

    def _clean_params(self, params: dict | None) -> dict:
        if not params:
            return {}
        return {k: v for k, v in params.items() if v is not None}

    async def get(self, path: str, params: dict | None = None) -> Any:
        """GET with bounded retry-with-backoff on 429/5xx (idempotent, safe to retry)."""
        start = time.monotonic()
        attempt = 0
        while True:
            try:
                async with httpx.AsyncClient(
                    timeout=httpx.Timeout(_READ_TIMEOUT, connect=_CONNECT_TIMEOUT)
                ) as client:
                    resp = await client.get(
                        f"{self._base_url}{path}",
                        headers=self._headers(),
                        params=self._clean_params(params),
                    )
            except (httpx.TimeoutException, httpx.ConnectError) as exc:
                raise SquareError(0, "upstream_error", str(exc), True) from exc

            if resp.status_code == 429 or resp.status_code >= 500:
                elapsed = time.monotonic() - start
                delay = self._retry_delay(resp, attempt)
                if attempt >= _MAX_RETRY_ATTEMPTS or elapsed + delay > _MAX_TOTAL_SECONDS:
                    self._raise_for_status(resp)
                await asyncio.sleep(delay)
                attempt += 1
                continue

            self._raise_for_status(resp)
            return resp.json() if resp.status_code != 204 else None

    async def post(
        self,
        path: str,
        json_body: dict | None = None,
        idempotency_key: str | None = None,
    ) -> Any:
        """POST — never auto-retried (only safe-to-retry via the caller's own idempotency key)."""
        body = self._clean_params(json_body)
        if idempotency_key is not None:
            body["idempotency_key"] = idempotency_key
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(_READ_TIMEOUT, connect=_CONNECT_TIMEOUT)
            ) as client:
                resp = await client.post(
                    f"{self._base_url}{path}",
                    headers=self._headers(),
                    json=body,
                )
        except (httpx.TimeoutException, httpx.ConnectError) as exc:
            raise SquareError(0, "upstream_error", str(exc), True) from exc

        self._raise_for_status(resp)
        if 300 <= resp.status_code < 400:
            raise SquareError(resp.status_code, "upstream_error", "Square answered with a redirect.", False)
        if resp.status_code == 204:
            return None
        try:
            return resp.json()
        except ValueError:
            raise SquareError(resp.status_code, "upstream_error", "Square answered with a non-JSON body.", False) from None

    def _retry_delay(self, resp: httpx.Response, attempt: int) -> float:
        retry_after = resp.headers.get("Retry-After")
        if retry_after is not None:
            try:
                return max(0.0, float(retry_after))
            except ValueError:
                pass
        return min(_BACKOFF_BASE_SECONDS * (2**attempt), _BACKOFF_CAP_SECONDS)

    def _raise_for_status(self, resp: httpx.Response) -> None:
        if resp.status_code >= 400:
            code, retryable = _status_to_code(resp.status_code)
            raise SquareError(resp.status_code, code, _extract_message(resp), retryable)


GENERATED_API_VERSION = "2026-12-16"  # Square release the generated tools were built from (spec info + Square-Version default)


class GeneratedClient:
    """Adapter for spec-generated tools (tools/generated.py): any method, spec paths (/v2/..., /oauth2/...), body only.

    A read (GET, or a POST marked read=True) is retried on 429/5xx like SquareClient.get. A change is sent exactly once:
    never retried, redirects are not followed, and anything that is not a clean JSON answer is raised so the caller can
    say the outcome is unknown. Errors are raised as SquareError (status_code set).
    """

    def __init__(self, client: "SquareClient | SquareError") -> None:
        self._client = client

    @staticmethod
    def _multipart(body: Any) -> tuple[dict, list]:
        """{request: {...}, file_base64, file_name, content_type} -> (form data, files) for a Square upload."""
        if not isinstance(body, dict) or not isinstance(body.get("request"), dict):
            raise SquareError(400, "invalid_argument", "body must be an object with request (object), file_base64, file_name and content_type.", False)
        for k in ("file_base64", "file_name", "content_type"):
            if not isinstance(body.get(k), str) or not body[k]:
                raise SquareError(400, "invalid_argument", f"body.{k} is required (string).", False)
        try:
            raw = base64.b64decode(body["file_base64"], validate=True)
        except (ValueError, binascii.Error):
            raise SquareError(400, "invalid_argument", "body.file_base64 is not valid base64.", False) from None
        if len(raw) > _MAX_UPLOAD_BYTES:
            raise SquareError(400, "invalid_argument", "The file is larger than 15 MB.", False)
        data = {"request": json.dumps(body["request"])}
        return data, [("image_file", (body["file_name"], raw, body["content_type"]))]

    async def request(
        self, method: str, path: str, *, params=None, json_body=None, headers=None, multipart_body=None, read: bool = False,
        **_unused: Any,
    ) -> Any:
        if isinstance(self._client, SquareError):  # e.g. invalid X-Square-Environment: surfaces as invalid_argument
            raise self._client
        if not path.startswith("/"):
            raise SquareError(400, "invalid_argument", "Invalid path", False)
        c = self._client
        origin = c._base_url[: -len("/v2")] if c._base_url.endswith("/v2") else c._base_url
        hdrs = {**(headers or {}), **c._headers(), "Square-Version": GENERATED_API_VERSION}
        files = data = None
        if multipart_body is not None:
            data, files = self._multipart(multipart_body)
            hdrs.pop("Content-Type", None)  # httpx sets the multipart boundary
        query = c._clean_params(params)
        safe = method == "GET" or read
        start = time.monotonic()
        attempt = 0
        while True:
            try:
                async with httpx.AsyncClient(
                    timeout=httpx.Timeout(_READ_TIMEOUT, connect=_CONNECT_TIMEOUT), follow_redirects=False
                ) as http:
                    resp = await http.request(method, f"{origin}{path}", headers=hdrs, params=query or None,
                                              json=json_body if files is None else None, data=data, files=files)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                raise SquareError(0, "upstream_error", str(exc), safe) from exc
            if safe and (resp.status_code == 429 or resp.status_code >= 500):
                delay = c._retry_delay(resp, attempt)
                if attempt >= _MAX_RETRY_ATTEMPTS or time.monotonic() - start + delay > _MAX_TOTAL_SECONDS:
                    c._raise_for_status(resp)
                await asyncio.sleep(delay)
                attempt += 1
                continue
            c._raise_for_status(resp)
            if 300 <= resp.status_code < 400:
                raise SquareError(resp.status_code, "upstream_error", "The vendor answered with a redirect.", False)
            if resp.status_code == 204 or not resp.content:
                return None
            try:
                return resp.json()
            except ValueError:
                if not safe:
                    raise SquareError(resp.status_code, "upstream_error", "The vendor answered with a non-JSON body.", False) from None
                return resp.text[:20000]
