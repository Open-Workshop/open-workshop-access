from __future__ import annotations

import asyncio
import hashlib
import hmac
import secrets
import sys
from collections import OrderedDict
from dataclasses import dataclass
from http.cookiejar import CookieJar, DefaultCookiePolicy
from threading import Lock
from time import monotonic

import httpx
from fastapi import Request

from open_workshop_access import settings as config
from open_workshop_access.contracts.state import AccessState


_ManagerContextCacheKey = tuple[bytes, bytes, tuple[int, ...], tuple[int, ...], tuple[int, ...]]
_ManagerContextInflightKey = tuple[int, _ManagerContextCacheKey]
_cache_key_secret = secrets.token_bytes(32)


@dataclass(frozen=True)
class _CachedManagerContext:
    value: AccessState
    expires_at: float
    weight: int


_manager_context_cache: OrderedDict[_ManagerContextCacheKey, _CachedManagerContext] = OrderedDict()
_manager_context_inflight: dict[
    _ManagerContextInflightKey,
    asyncio.Task[AccessState],
] = {}
_manager_context_cache_lock = Lock()
_manager_context_next_prune_at = 0.0
_manager_context_cache_bytes = 0
_manager_context_uncached_inflight = 0


class ManagerCallbackError(RuntimeError):
    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class _RejectResponseCookies(DefaultCookiePolicy):
    """Do not share a Manager response's cookies with other users."""

    def set_ok(self, cookie, request):
        return False


def create_manager_http_client() -> httpx.AsyncClient:
    """Create a pooled client; authentication cookies belong to each request."""
    return httpx.AsyncClient(
        timeout=httpx.Timeout(float(config.REQUEST_TIMEOUT_SECONDS)),
        cookies=CookieJar(policy=_RejectResponseCookies()),
    )


def _session_cookies(request: Request) -> dict[str, str]:
    cookies: dict[str, str] = {}

    access_token = request.cookies.get("accessToken", "")
    if access_token:
        cookies["accessToken"] = access_token

    refresh_token = request.cookies.get("refreshToken", "")
    if refresh_token:
        cookies["refreshToken"] = refresh_token

    return cookies


def _normalize_mod_ids(mod_ids: list[int] | int | None) -> list[int]:
    if mod_ids is None:
        return []
    if isinstance(mod_ids, int):
        return [mod_ids]
    return [int(mod_id) for mod_id in mod_ids]


def _manager_context_cache_key(
    request: Request,
    *,
    normalized_mod_ids: list[int],
    normalized_modpack_ids: list[int],
    normalized_game_ids: list[int] | tuple[int, ...] = (),
) -> _ManagerContextCacheKey:
    return (
        hmac.digest(_cache_key_secret, request.cookies.get("accessToken", "").encode("utf-8"), hashlib.sha256),
        hmac.digest(_cache_key_secret, request.cookies.get("refreshToken", "").encode("utf-8"), hashlib.sha256),
        tuple(normalized_mod_ids),
        tuple(normalized_modpack_ids),
        tuple(normalized_game_ids),
    )


def _cache_weight(key: _ManagerContextCacheKey, value: AccessState, budget: int) -> int:
    # Include nested Pydantic values and container overhead; shared references
    # are counted once. Stop early when the entry cannot fit in the budget.
    seen: set[int] = set()
    pending: list[object] = [key, value]
    size = 256  # OrderedDict entry and bookkeeping overhead.
    while pending and size <= budget:
        item = pending.pop()
        if id(item) in seen:
            continue
        seen.add(id(item))
        size += sys.getsizeof(item)
        if isinstance(item, dict):
            pending.extend(item.keys())
            pending.extend(item.values())
        elif isinstance(item, (list, tuple, set, frozenset)):
            pending.extend(item)
        elif hasattr(item, "__pydantic_fields_set__"):
            pending.extend((item.__dict__, item.__pydantic_fields_set__))
    return size


def _discard_cached_context(key: _ManagerContextCacheKey) -> None:
    global _manager_context_cache_bytes
    removed = _manager_context_cache.pop(key, None)
    if removed is not None:
        _manager_context_cache_bytes -= removed.weight


def _prune_expired_manager_contexts(now: float) -> None:
    global _manager_context_next_prune_at

    if now < _manager_context_next_prune_at:
        return

    for key, cached in list(_manager_context_cache.items()):
        if cached.expires_at <= now:
            _discard_cached_context(key)
    _manager_context_next_prune_at = now + 1.0


def _clear_manager_context_cache() -> None:
    global _manager_context_next_prune_at, _manager_context_cache_bytes

    with _manager_context_cache_lock:
        _manager_context_cache.clear()
        _manager_context_inflight.clear()
        _manager_context_cache_bytes = 0
        _manager_context_next_prune_at = 0.0


def _remember_manager_context_result(
    task: asyncio.Task[AccessState],
    *,
    cache_key: _ManagerContextCacheKey,
    inflight_key: _ManagerContextInflightKey,
    ttl: float,
) -> None:
    global _manager_context_cache_bytes
    if task.cancelled() or task.exception() is not None:
        value = None
        weight = 0
    else:
        value = task.result()
        budget = max(0, int(config.MANAGER_CONTEXT_CACHE_MAX_BYTES))
        weight = _cache_weight(cache_key, value, budget)
    with _manager_context_cache_lock:
        if _manager_context_inflight.get(inflight_key) is not task:
            return
        del _manager_context_inflight[inflight_key]
        max_entries = max(0, int(config.MANAGER_CONTEXT_CACHE_MAX_ENTRIES))
        budget = max(0, int(config.MANAGER_CONTEXT_CACHE_MAX_BYTES))
        if value is None or max_entries == 0 or weight > budget:
            return

        now = monotonic()
        _prune_expired_manager_contexts(now)
        _discard_cached_context(cache_key)
        while _manager_context_cache and (
            len(_manager_context_cache) >= max_entries or _manager_context_cache_bytes + weight > budget
        ):
            _discard_cached_context(next(iter(_manager_context_cache)))
        _manager_context_cache[cache_key] = _CachedManagerContext(
            value=value,
            expires_at=now + ttl,
            weight=weight,
        )
        _manager_context_cache_bytes += weight


async def _request_manager_context(
    request: Request,
    *,
    normalized_mod_ids: list[int],
    normalized_modpack_ids: list[int],
    normalized_game_ids: list[int] | tuple[int, ...] = (),
) -> AccessState:
    body: dict[str, object] | None = None
    if normalized_mod_ids or normalized_modpack_ids or normalized_game_ids:
        body = {}
        if normalized_mod_ids:
            body["mods_ids"] = normalized_mod_ids
        if normalized_modpack_ids:
            body["modpacks_ids"] = normalized_modpack_ids
        if normalized_game_ids:
            body["games_ids"] = normalized_game_ids

    url = config.MANAGER_URL.rstrip("/") + "/internal/access/context"
    headers = {"Authorization": f"Bearer {config.ACCESS_CALLBACK_TOKEN}"}
    try:
        post_kwargs: dict[str, object] = {
            "headers": headers,
            "cookies": _session_cookies(request),
        }
        if body is not None:
            post_kwargs["json"] = body
        outgoing = httpx.Request("POST", url, **post_kwargs)
        response = await request.app.state.manager_http_client.send(outgoing)
    except httpx.TimeoutException as exc:  # pragma: no cover - network timeout
        raise ManagerCallbackError(
            f"Manager callback timed out: {exc}",
            status_code=504,
        ) from exc
    except httpx.HTTPError as exc:  # pragma: no cover - network failure
        raise ManagerCallbackError(
            f"Manager callback failed: {exc}",
            status_code=502,
        ) from exc

    if response.status_code >= 400:
        raise ManagerCallbackError(
            f"Manager callback rejected request with status {response.status_code}",
            status_code=response.status_code,
        )

    try:
        data = response.json()
    except ValueError as exc:  # pragma: no cover - invalid manager payload
        raise ManagerCallbackError(
            "Manager callback returned invalid JSON",
            status_code=502,
        ) from exc

    return AccessState.model_validate(data)


async def fetch_manager_context(
    request: Request,
    *,
    mod_ids: list[int] | int | None = None,
    modpack_ids: list[int] | int | None = None,
    game_ids: list[int] | int | None = None,
) -> AccessState:
    global _manager_context_uncached_inflight
    normalized_mod_ids = _normalize_mod_ids(mod_ids)
    normalized_modpack_ids = _normalize_mod_ids(modpack_ids)
    normalized_game_ids = _normalize_mod_ids(game_ids)
    ttl = float(config.MANAGER_CONTEXT_CACHE_TTL_SECONDS)
    if ttl <= 0:
        with _manager_context_cache_lock:
            if len(_manager_context_inflight) + _manager_context_uncached_inflight >= max(1, config.MANAGER_CONTEXT_MAX_INFLIGHT):
                raise ManagerCallbackError("Manager callback capacity reached", status_code=503)
            _manager_context_uncached_inflight += 1
        try:
            return await _request_manager_context(
                request,
                normalized_mod_ids=normalized_mod_ids,
                normalized_modpack_ids=normalized_modpack_ids,
                normalized_game_ids=normalized_game_ids,
            )
        finally:
            with _manager_context_cache_lock:
                _manager_context_uncached_inflight -= 1

    cache_key = _manager_context_cache_key(
        request,
        normalized_mod_ids=normalized_mod_ids,
        normalized_modpack_ids=normalized_modpack_ids,
        normalized_game_ids=normalized_game_ids,
    )
    loop_id = id(asyncio.get_running_loop())
    inflight_key = (loop_id, cache_key)

    with _manager_context_cache_lock:
        now = monotonic()
        _prune_expired_manager_contexts(now)
        cached = _manager_context_cache.get(cache_key)
        if cached is not None and cached.expires_at > now:
            _manager_context_cache.move_to_end(cache_key)
            return cached.value
        if cached is not None:
            _discard_cached_context(cache_key)

        task = _manager_context_inflight.get(inflight_key)
        if task is None:
            if len(_manager_context_inflight) + _manager_context_uncached_inflight >= max(1, config.MANAGER_CONTEXT_MAX_INFLIGHT):
                raise ManagerCallbackError("Manager callback capacity reached", status_code=503)
            task = asyncio.create_task(
                _request_manager_context(
                    request,
                    normalized_mod_ids=normalized_mod_ids,
                    normalized_modpack_ids=normalized_modpack_ids,
                    normalized_game_ids=normalized_game_ids,
                )
            )
            _manager_context_inflight[inflight_key] = task
            task.add_done_callback(
                lambda completed_task: _remember_manager_context_result(
                    completed_task,
                    cache_key=cache_key,
                    inflight_key=inflight_key,
                    ttl=ttl,
                )
            )

    return await asyncio.shield(task)
