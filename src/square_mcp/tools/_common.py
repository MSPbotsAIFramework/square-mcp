import json
from collections.abc import Awaitable, Callable

from ..api_client import SquareClient, SquareError

_NOT_CONFIGURED = SquareError(
    0,
    "not_configured",
    "Square credentials are not configured for this request.",
    False,
)


def dumps(payload: object) -> str:
    """Compact, token-economical JSON serialization (SOP §2.5)."""
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def error_envelope(error: SquareError) -> str:
    return dumps(
        {"error": {"code": error.code, "message": error.message, "retryable": error.retryable}}
    )


UNKNOWN = (
    "Result unknown: the change may already have been carried out. "
    "Check in Square first; do not run it again before that."
)
NOT_RUN = "Not carried out: Square is rate limiting (HTTP 429). Nothing was changed. Wait a moment, then it can be sent again."


def write_error_envelope(error: SquareError) -> str:
    """Error answer of a change that was sent once: only a 429 or a clear 4xx says nothing happened."""
    st = error.status_code
    if st == 429:
        return dumps({"error": {"code": "rate_limited", "message": NOT_RUN, "retryable": True, "http_status": st}})
    if 400 <= st < 500 and st != 408:
        return dumps({"error": {"code": error.code, "message": error.message, "retryable": False, "http_status": st}})
    if st == 0 and error.code != "upstream_error":  # not configured, bad environment: nothing was sent
        return error_envelope(error)
    err = {"code": "upstream_error", "message": UNKNOWN, "retryable": False}
    if st:
        err["http_status"] = st
    return dumps({"error": err})


async def run_tool(
    client_factory: Callable[[], SquareClient | None],
    call: Callable[[SquareClient], Awaitable[str]],
    write: bool = False,
) -> str:
    """Resolve a client for the current request and run `call`, mapping any
    SquareError (including one raised by client_factory itself, e.g. an
    invalid X-Square-Environment value, AC4) to the SOP §4 error envelope.

    Centralizing this means every tool function only expresses its own
    request/response shape, not error-handling boilerplate.
    """
    try:
        client = client_factory()
    except SquareError as e:
        return error_envelope(e)
    if client is None:
        return error_envelope(_NOT_CONFIGURED)
    try:
        return await call(client)
    except SquareError as e:
        return write_error_envelope(e) if write else error_envelope(e)
