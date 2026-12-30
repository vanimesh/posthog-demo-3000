
import asyncio

from services.tool_registry_cache import (
    get_tool_registry,
    get_registry_cache_status,
    refresh_tool_registry,
)


async def main():

    print("=" * 65)
    print("POSTHOG IN-MEMORY REGISTRY CACHE TEST")
    print("=" * 65)

    # TEST 1: First request - expected cache miss.
    print("\nTEST 1: First registry request")

    registry_1 = await get_tool_registry()

    print(f"Tools returned: {len(registry_1)}")
    print("Cache status:", get_registry_cache_status())

    # TEST 2: Second request - expected cache hit.
    print("\nTEST 2: Second registry request")

    registry_2 = await get_tool_registry()

    print(f"Tools returned: {len(registry_2)}")
    print("Cache status:", get_registry_cache_status())

    # TEST 3: Verify both registries contain the same tools.
    print("\nTEST 3: Registry consistency")

    names_1 = set(registry_1.keys())
    names_2 = set(registry_2.keys())

    print(f"First registry tools:  {len(names_1)}")
    print(f"Second registry tools: {len(names_2)}")
    print(f"Same tool names:       {names_1 == names_2}")

    # TEST 4: Verify schemas are still available.
    print("\nTEST 4: Schema availability")

    tools_without_schemas = [
        name
        for name, details in registry_2.items()
        if not details.get("input_schema")
    ]

    print(
        f"Tools without schemas: {len(tools_without_schemas)}"
    )

    # TEST 5: Verify callers cannot modify the cached registry.
    print("\nTEST 5: Cache isolation")

    original_count = len(registry_2)

    registry_2["test_tool"] = {
        "name": "test_tool",
        "description": "Temporary test entry",
        "input_schema": {},
    }

    registry_3 = await get_tool_registry()

    print(f"Original tool count: {original_count}")
    print(f"Cached tool count:   {len(registry_3)}")
    print(
        "Cache protected:",
        "test_tool" not in registry_3,
    )

    # TEST 6: Explicit refresh.
    print("\nTEST 6: Explicit cache refresh")

    refreshed_registry = await refresh_tool_registry()

    print(f"Tools after refresh: {len(refreshed_registry)}")
    print("Cache status:", get_registry_cache_status())

    # Final validation.
    print("\nFINAL VALIDATION")

    assert len(registry_1) == 27
    assert names_1 == names_2
    assert not tools_without_schemas
    assert "test_tool" not in registry_3
    assert len(refreshed_registry) == 27

    print("\nSUCCESS: Registry cache tests passed.")


if __name__ == "__main__":
    asyncio.run(main())
