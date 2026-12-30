
import asyncio
import traceback

from services.tool_registry_cache import get_tool_registry
from services.schema_broker import get_gemini_schemas_for_tools


async def main():

    print("=" * 60)
    print("SCHEMA BROKER TEST")
    print("=" * 60)

    try:
        # Get the actual dynamically discovered registry.
        registry = await get_tool_registry()

        print(f"\nFull registry contains: {len(registry)} tools")

        # --------------------------------------------------
        # TEST 1: Request two actual tool schemas
        # --------------------------------------------------

        print("\nTEST 1: Request selected schemas")

        requested_tools = [
            "query-trends",
            "query-funnel",
        ]

        result = get_gemini_schemas_for_tools(
            registry,
            requested_tools,
        )

        print("Requested tools:", result["requested_tools"])
        print("Selected tools:", result["selected_tools"])
        print("Gemini declarations:", result["schema_count"])
        print("Unknown tools:", result["unknown_tools"])
        print("Conversion errors:", len(result["errors"]))

        assert result["schema_count"] == 2
        assert len(result["unknown_tools"]) == 0
        assert len(result["errors"]) == 0

        # --------------------------------------------------
        # TEST 2: Validate Gemini-to-MCP name mapping
        # --------------------------------------------------

        print("\nTEST 2: Validate name mapping")

        print("Name map:", result["name_map"])

        assert len(result["name_map"]) == 2

        mapped_tools = set(result["name_map"].values())

        assert mapped_tools == set(requested_tools)

        print("Name mapping validation: SUCCESS")

        # --------------------------------------------------
        # TEST 3: Unknown tool handling
        # --------------------------------------------------

        print("\nTEST 3: Unknown tool handling")

        unknown_result = get_gemini_schemas_for_tools(
            registry,
            ["this-tool-does-not-exist"],
        )

        print("Unknown tools:", unknown_result["unknown_tools"])
        print("Declarations:", unknown_result["schema_count"])

        assert len(unknown_result["unknown_tools"]) == 1
        assert unknown_result["schema_count"] == 0

        print("Unknown tool handling: SUCCESS")

        # --------------------------------------------------
        # TEST 4: Empty request
        # --------------------------------------------------

        print("\nTEST 4: Empty schema request")

        empty_result = get_gemini_schemas_for_tools(
            registry,
            [],
        )

        assert empty_result["schema_count"] == 0
        assert empty_result["selected_tools"] == []

        print("Empty request handling: SUCCESS")

        # --------------------------------------------------
        # TEST 5: Duplicate tool names
        # --------------------------------------------------

        print("\nTEST 5: Duplicate tool handling")

        duplicate_result = get_gemini_schemas_for_tools(
            registry,
            ["query-trends", "query-trends"],
        )

        assert duplicate_result["schema_count"] == 1

        print("Duplicate requests removed: SUCCESS")

        # --------------------------------------------------
        # TEST 6: Full registry remains unchanged
        # --------------------------------------------------

        print("\nTEST 6: Registry integrity")

        print("Original registry tools:", len(registry))

        assert len(registry) == 27

        print("Registry integrity: SUCCESS")

        # --------------------------------------------------
        # FINAL VALIDATION
        # --------------------------------------------------

        print("\n" + "=" * 60)
        print("FINAL VALIDATION")
        print("=" * 60)

        print("SUCCESS: Schema broker tests passed.")

    except Exception as exc:
        print("\nSCHEMA BROKER TEST FAILED")
        print("Error:", exc)
        traceback.print_exc()


if __name__ == "__main__":
    asyncio.run(main())
