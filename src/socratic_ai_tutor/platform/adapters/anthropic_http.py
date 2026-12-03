"""The HTTP side of the model gateway: the Anthropic Messages API over `httpx`, through an injected client (specs/009-platform FR-PLT-5,
T012; PLT-D15). No model SDK.

A transport sends one `WireRequest` and returns the answer or a `TransportError`: a timeout when nothing came in time, a network error
when the provider could not be reached or the connection broke. It never raises. The API key is read from the environment variable
`ANTHROPIC_API_KEY` by name, added to the request here and nowhere else, and never appears in a `repr`, a log line or a configuration
hash. In a cloud development session the session's proxy may inject the key for this host, and the variable may then hold any placeholder.

The client is injected so that a test supplies a `httpx.MockTransport` or a client for a local server; by default one client is kept for
the life of the transport, so that connections are reused (the latency budget of a lesson turn has no room for a handshake each time).
Close it with `aclose()` (async) or `close()` (sync).
"""

from __future__ import annotations

import os
from collections.abc import Mapping

import httpx

from socratic_ai_tutor.platform.domain.wire import TransportError, WireRequest, WireResponse, parse_retry_after

__all__ = ["ENV_KEY", "AnthropicAsyncTransport", "AnthropicSyncTransport", "MissingCredentials", "key_from_environment"]

ENV_KEY = "ANTHROPIC_API_KEY"
KEY_HEADER = "x-api-key"


class MissingCredentials(Exception):
    """`ANTHROPIC_API_KEY` is not set. The message names the variable, never a value."""


def key_from_environment(environ: Mapping[str, str] | None = None) -> str:
    env = os.environ if environ is None else environ
    key = env.get(ENV_KEY, "").strip()
    if not key:
        raise MissingCredentials(f"{ENV_KEY} is not set (in a cloud session any placeholder works: the session proxy injects the key)")
    return key


def _headers(request: WireRequest, key: str) -> dict[str, str]:
    return {**dict(request.headers), KEY_HEADER: key}


def _timeout(request: WireRequest) -> httpx.Timeout:
    return httpx.Timeout(request.timeout_s, connect=request.connect_timeout_s)


def _response(response: httpx.Response) -> WireResponse:
    return WireResponse(response.status_code, response.content, parse_retry_after(response.headers.get("retry-after")))


class AnthropicAsyncTransport:
    """`AsyncTransport` over an `httpx.AsyncClient`."""

    def __init__(self, key: str, *, client: httpx.AsyncClient | None = None) -> None:
        if not key:
            raise ValueError("an API key (or, in a cloud session, a placeholder) is required")
        self._key = key
        self._client = client
        self._owned = client is None

    def __repr__(self) -> str:  # never the key
        return "AnthropicAsyncTransport()"

    async def send(self, request: WireRequest) -> WireResponse | TransportError:
        if self._client is None:
            self._client = httpx.AsyncClient()  # trusts the environment's proxy and CA settings
        try:
            response = await self._client.post(
                request.url, headers=_headers(request, self._key), content=request.body, timeout=_timeout(request)
            )
        except httpx.TimeoutException:
            return TransportError("timeout")
        except Exception:  # noqa: BLE001  (every other failure to get an answer is an outage: nothing is raised to the gateway)
            return TransportError("network")
        return _response(response)

    async def aclose(self) -> None:
        if self._client is not None and self._owned:
            await self._client.aclose()
            self._client = None


class AnthropicSyncTransport:
    """`SyncTransport` over an `httpx.Client`."""

    def __init__(self, key: str, *, client: httpx.Client | None = None) -> None:
        if not key:
            raise ValueError("an API key (or, in a cloud session, a placeholder) is required")
        self._key = key
        self._client = client
        self._owned = client is None

    def __repr__(self) -> str:  # never the key
        return "AnthropicSyncTransport()"

    def send(self, request: WireRequest) -> WireResponse | TransportError:
        if self._client is None:
            self._client = httpx.Client()
        try:
            response = self._client.post(
                request.url, headers=_headers(request, self._key), content=request.body, timeout=_timeout(request)
            )
        except httpx.TimeoutException:
            return TransportError("timeout")
        except Exception:  # noqa: BLE001  (every other failure to get an answer is an outage: nothing is raised to the gateway)
            return TransportError("network")
        return _response(response)

    def close(self) -> None:
        if self._client is not None and self._owned:
            self._client.close()
            self._client = None
