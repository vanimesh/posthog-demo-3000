
import asyncio
import json
from pathlib import Path

from services.mcp_client import posthog_mcp_connection
from services.tool_registry import discover_tool_registry
from services.tool_adapter import build_gemini_tool_declarations


# Save report in the project root directory
PROJECT_ROOT = Path(__file__).resolve().parents[1]
REPORT_FILE = PROJECT_ROOT / "schema_adapter_report.json"


async def main():

    async with posthog_mcp_connection() as client:

        print("Connected to PostHog MCP")

        # Step 1: Discover PostHog tools
        registry = await discover_tool_registry(client)

        # Step 2: Convert schemas
        result = build_gemini_tool_declarations(registry)

        declarations = result["declarations"]
        name_map = result["name_map"]
        errors = result["errors"]

        # Step 3: Collect complex schemas for inspection
        tools_to_inspect = [
            "query-trends",
            "read-data-schema"
        ]

        complex_schemas = {}

        for tool_name in tools_to_inspect:
            if tool_name in registry:
                complex_schemas[tool_name] = (
                    registry[tool_name]["input_schema"]
                )

        # Step 4: Prepare complete report
        report = {
            "summary": {
                "mcp_tools_discovered": len(registry),
                "gemini_declarations_created": len(declarations),
                "conversion_errors": len(errors)
            },
            "successful_tools": [
                declaration["name"]
                for declaration in declarations
            ],
            "name_mapping": name_map,
            "conversion_errors": errors,
            "complex_schemas": complex_schemas
        }

        # Step 5: Save report as JSON
        with open(REPORT_FILE, "w", encoding="utf-8") as file:
            json.dump(
                report,
                file,
                indent=2,
                ensure_ascii=False
            )

        # Step 6: Display concise terminal summary
        print("\n========== ADAPTER SUMMARY ==========")
        print("MCP tools discovered:", len(registry))
        print("Gemini declarations created:", len(declarations))
        print("Conversion errors:", len(errors))

        print("\n========== CONVERSION ERRORS ==========")

        for error in errors:
            print(f"- {error['tool']}: {error['error']}")

        print("\n========== REPORT SAVED ==========")
        print(REPORT_FILE)

        print("\nOpen this JSON file in VS Code for full schema inspection.")


if __name__ == "__main__":
    asyncio.run(main())
