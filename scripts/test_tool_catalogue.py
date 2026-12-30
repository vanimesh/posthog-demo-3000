
import asyncio
import json

from services.mcp_client import posthog_mcp_connection
from services.tool_registry import discover_tool_registry
from services.tool_catalogue import (
    build_tool_catalogue,
    render_tool_catalogue,
)


async def main():

    print("=" * 65)
    print("POSTHOG COMPACT TOOL CATALOGUE TEST")
    print("=" * 65)

    # Step 1: Connect to PostHog MCP.
    async with posthog_mcp_connection() as client:

        # Step 2: Discover all tools dynamically.
        registry = await discover_tool_registry(client)

        # Step 3: Measure the full registry size.
        full_registry_json = json.dumps(
            registry,
            ensure_ascii=False,
            default=str,
        )

        # Step 4: Build the compact catalogue.
        catalogue = build_tool_catalogue(registry)

        catalogue_text = render_tool_catalogue(catalogue)

        # Step 5: Validate tool names.
        registry_names = set(registry.keys())

        catalogue_names = {
            tool["name"] for tool in catalogue
        }

        missing_tools = registry_names - catalogue_names
        unexpected_tools = catalogue_names - registry_names

        print("\nDISCOVERY SUMMARY")
        print("-" * 65)

        print(f"Tools discovered:       {len(registry)}")
        print(f"Catalogue entries:      {len(catalogue)}")
        print(f"Missing tools:          {len(missing_tools)}")
        print(f"Unexpected tools:       {len(unexpected_tools)}")

        # Step 6: Compare sizes.
        full_chars = len(full_registry_json)
        catalogue_chars = len(catalogue_text)

        reduction = (
            (1 - catalogue_chars / full_chars) * 100
            if full_chars else 0
        )

        print("\nSIZE COMPARISON")
        print("-" * 65)

        print(f"Full registry characters: {full_chars:,}")
        print(f"Catalogue characters:     {catalogue_chars:,}")
        print(f"Character reduction:      {reduction:.2f}%")

        # Step 7: Display catalogue.
        print("\nCOMPACT CATALOGUE")
        print("-" * 65)
        print(catalogue_text)

        # Step 8: Check schema availability.
        tools_without_schemas = [
            name
            for name, details in registry.items()
            if not details.get("input_schema")
        ]

        print("\nVALIDATION")
        print("-" * 65)

        print(
            f"Tools without input schemas: "
            f"{len(tools_without_schemas)}"
        )

        if missing_tools:
            print("Missing tools:", sorted(missing_tools))

        if unexpected_tools:
            print("Unexpected tools:", sorted(unexpected_tools))

        if tools_without_schemas:
            print("Tools without schemas:", tools_without_schemas)

        if missing_tools or unexpected_tools:
            raise AssertionError(
                "Catalogue does not match discovered registry."
            )

        print("\nSUCCESS: Compact catalogue validation passed.")


if __name__ == "__main__":
    asyncio.run(main())
