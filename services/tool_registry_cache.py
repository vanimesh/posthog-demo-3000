
import asyncio
import copy
import time
import threading
from concurrent.futures import Future
from typing import Any, Optional

from services.mcp_client import posthog_mcp_connection
from services.tool_registry import discover_tool_registry


# Default cache lifetime: 24 hours.
DEFAULT_TTL_SECONDS = 24 * 60 * 60


# Shared state within this Python process.
_registry_cache: Optional[dict[str, Any]] = None
_cache_created_at: Optional[float] = None

# Protects cache state and concurrent discovery coordination.
_state_lock = threading.Lock()

# Shared future prevents multiple requests from discovering simultaneously.
_inflight_refresh: Optional[Future] = None


async def discover_and_cache_registry() -> dict[str, Any]:
    """Discover tools through MCP and populate the registry cache."""

    global _registry_cache
    global _cache_created_at
    global _inflight_refresh

    async with posthog_mcp_connection() as client:
        registry = await discover_tool_registry(client)

    if not registry:
        raise RuntimeError("PostHog MCP returned an empty tool registry.")

    with _state_lock:
        _registry_cache = copy.deepcopy(registry)
        _cache_created_at = time.monotonic()

        cached_registry = copy.deepcopy(_registry_cache)

    return cached_registry


async def get_tool_registry(
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
    force_refresh: bool = False,
) -> dict[str, Any]:
    """
    Return the cached tool registry.

    Discover tools only when:
    - Cache is empty.
    - Cache has expired.
    - force_refresh=True.

    Concurrent requests share one discovery operation.
    """

    global _inflight_refresh
    global _registry_cache
    global _cache_created_at

    if ttl_seconds < 0:
        raise ValueError("TTL cannot be negative.")

    with _state_lock:

        cache_exists = _registry_cache is not None

        cache_valid = (
            cache_exists
            and _cache_created_at is not None
            and (time.monotonic() - _cache_created_at) < ttl_seconds
        )

        # Return valid cached data immediately.
        if cache_valid and not force_refresh:
            print("[Registry Cache] CACHE HIT")
            return copy.deepcopy(_registry_cache)

        # Reuse an existing discovery operation if one is running.
        if _inflight_refresh is not None:
            print("[Registry Cache] Waiting for ongoing discovery...")
            refresh_future = _inflight_refresh
            is_loader = False

        else:
            print("[Registry Cache] CACHE MISS - discovering tools...")

            refresh_future = Future()
            _inflight_refresh = refresh_future
            is_loader = True

    if is_loader:

        try:
            registry = await discover_and_cache_registry()

            refresh_future.set_result(registry)

            print(
                f"[Registry Cache] Stored {len(registry)} tools in memory."
            )

        except Exception as exc:

            # Preserve the last known good registry if refresh fails.
            with _state_lock:
                stale_registry = (
                    copy.deepcopy(_registry_cache)
                    if _registry_cache is not None
                    else None
                )

            if stale_registry is not None:
                print(
                    "[Registry Cache] Refresh failed. "
                    "Using last known good registry."
                )
                refresh_future.set_result(stale_registry)

            else:
                refresh_future.set_exception(exc)

        finally:
            with _state_lock:
                if _inflight_refresh is refresh_future:
                    _inflight_refresh = None

    # Works across async event loops and concurrent request threads.
    result = await asyncio.wrap_future(refresh_future)

    return copy.deepcopy(result)


def get_registry_cache_status() -> dict[str, Any]:
    """Return cache metadata without exposing the actual schemas."""

    with _state_lock:

        if _registry_cache is None:
            return {
                "loaded": False,
                "tool_count": 0,
                "age_seconds": None,
            }

        age_seconds = (
            time.monotonic() - _cache_created_at
            if _cache_created_at is not None
            else None
        )

        return {
            "loaded": True,
            "tool_count": len(_registry_cache),
            "age_seconds": round(age_seconds, 2),
        }


async def refresh_tool_registry() -> dict[str, Any]:
    """Explicitly request a registry refresh."""

    return await get_tool_registry(force_refresh=True)
