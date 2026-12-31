import asyncio
import copy
import time
import threading
from concurrent.futures import Future
from typing import Any

from services.mcp_client import posthog_mcp_connection
from services.tool_registry import discover_tool_registry


DEFAULT_TTL_SECONDS = 24 * 60 * 60

# Cache and refresh coordination are isolated by PostHog project ID.
_registry_cache: dict[int, dict[str, Any]] = {}
_cache_created_at: dict[int, float] = {}
_inflight_refresh: dict[int, Future] = {}

_state_lock = threading.Lock()


def _normalize_project_id(project_id: int) -> int:
    try:
        normalized = int(project_id)
    except (TypeError, ValueError) as exc:
        raise ValueError("A valid PostHog project ID is required.") from exc

    if normalized <= 0:
        raise ValueError("PostHog project ID must be a positive integer.")

    return normalized


async def discover_and_cache_registry(project_id: int) -> dict[str, Any]:
    """Discover tools for one project and update only that project's cache."""
    project_id = _normalize_project_id(project_id)

    async with posthog_mcp_connection(project_id) as client:
        registry = await discover_tool_registry(client)

    if not registry:
        raise RuntimeError(
            f"PostHog MCP returned an empty registry for project {project_id}."
        )

    with _state_lock:
        _registry_cache[project_id] = copy.deepcopy(registry)
        _cache_created_at[project_id] = time.monotonic()
        return copy.deepcopy(_registry_cache[project_id])


async def get_tool_registry(
    project_id: int,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
    force_refresh: bool = False,
) -> dict[str, Any]:
    """Return the registry belonging to project_id, refreshing when needed."""
    project_id = _normalize_project_id(project_id)

    if ttl_seconds < 0:
        raise ValueError("TTL cannot be negative.")

    with _state_lock:
        cached_registry = _registry_cache.get(project_id)
        created_at = _cache_created_at.get(project_id)

        cache_valid = (
            cached_registry is not None
            and created_at is not None
            and (time.monotonic() - created_at) < ttl_seconds
        )

        if cache_valid and not force_refresh:
            print(f"[Registry Cache] CACHE HIT | Project={project_id}")
            return copy.deepcopy(cached_registry)

        refresh_future = _inflight_refresh.get(project_id)

        if refresh_future is not None:
            print(
                "[Registry Cache] Waiting for ongoing discovery "
                f"| Project={project_id}"
            )
            is_loader = False
        else:
            print(
                f"[Registry Cache] CACHE MISS - discovering tools "
                f"| Project={project_id}"
            )
            refresh_future = Future()
            _inflight_refresh[project_id] = refresh_future
            is_loader = True

    if is_loader:
        try:
            registry = await discover_and_cache_registry(project_id)
            refresh_future.set_result(registry)
            print(
                f"[Registry Cache] Stored {len(registry)} tools "
                f"| Project={project_id}"
            )

        except Exception as exc:
            # A stale registry may only be reused for the SAME project.
            with _state_lock:
                stale_registry = _registry_cache.get(project_id)
                stale_registry = (
                    copy.deepcopy(stale_registry)
                    if stale_registry is not None
                    else None
                )

            if stale_registry is not None:
                print(
                    "[Registry Cache] Refresh failed; using last known "
                    f"registry for project {project_id}."
                )
                refresh_future.set_result(stale_registry)
            else:
                refresh_future.set_exception(exc)

        finally:
            with _state_lock:
                if _inflight_refresh.get(project_id) is refresh_future:
                    del _inflight_refresh[project_id]

    result = await asyncio.wrap_future(refresh_future)
    return copy.deepcopy(result)


def get_registry_cache_status(project_id: int | None = None) -> dict[str, Any]:
    """Return cache metadata, optionally for one project."""
    with _state_lock:
        if project_id is not None:
            normalized_id = _normalize_project_id(project_id)
            registry = _registry_cache.get(normalized_id)
            created_at = _cache_created_at.get(normalized_id)

            if registry is None:
                return {
                    "project_id": normalized_id,
                    "loaded": False,
                    "tool_count": 0,
                    "age_seconds": None,
                }

            age = (
                time.monotonic() - created_at
                if created_at is not None
                else None
            )
            return {
                "project_id": normalized_id,
                "loaded": True,
                "tool_count": len(registry),
                "age_seconds": round(age, 2) if age is not None else None,
            }

        projects = {}
        now = time.monotonic()

        for cached_project_id, registry in _registry_cache.items():
            created_at = _cache_created_at.get(cached_project_id)
            age = now - created_at if created_at is not None else None
            projects[str(cached_project_id)] = {
                "loaded": True,
                "tool_count": len(registry),
                "age_seconds": round(age, 2) if age is not None else None,
            }

        return {
            "loaded": bool(projects),
            "project_count": len(projects),
            "projects": projects,
        }


async def refresh_tool_registry(project_id: int) -> dict[str, Any]:
    """Explicitly refresh the registry for one project."""
    return await get_tool_registry(
        project_id=project_id,
        force_refresh=True,
    )
