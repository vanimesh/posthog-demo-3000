import asyncio
import json

from services.mcp_client import posthog_mcp_connection
from services.tool_registry import discover_tool_registry
from services.tool_adapter import build_gemini_tool_declarations
from services.mcp_executor import execute_mcp_tool


async def main():

    print("\nConnecting to PostHog MCP...")

    async with posthog_mcp_connection() as client:

        # Step 1: Discover available MCP tools.
        registry = await discover_tool_registry(client)

        print(f"\nDiscovered MCP tools: {len(registry)}")

        # Step 2: Build Gemini declarations and name mapping.
        adapter_result = build_gemini_tool_declarations(registry)

        declarations = adapter_result["declarations"]
        name_map = adapter_result["name_map"]
        errors = adapter_result["errors"]

        if errors:
            raise RuntimeError(
                f"Schema adapter reported errors: {errors}"
            )

        print(f"Gemini declarations: {len(declarations)}")

        # Step 3: Simulate a Gemini function call.
        gemini_function_name = "query_trends"

        if gemini_function_name not in name_map:
            raise RuntimeError(
                f"{gemini_function_name} was not discovered"
            )

        arguments = {
            "kind": "TrendsQuery",
            "series": [
                {
                    "kind": "EventsNode",
                    "event": "subscription_purchased"
                }
            ],
            "dateRange": {
                "date_from": "-7d"
            },
            "interval": "day"
        }

        print("\n========== SIMULATED GEMINI CALL ==========")

        print("Function:", gemini_function_name)

        print("Arguments:")
        print(json.dumps(arguments, indent=2))

        # Step 4: Execute through the generic executor.
        result = await execute_mcp_tool(
            mcp_client=client,
            gemini_function_name=gemini_function_name,
            arguments=arguments,
            name_map=name_map
        )

        # Step 5: Display normalized response.
        print("\n========== MCP EXECUTION RESULT ==========")

        print(
            json.dumps(
                result,
                indent=2,
                default=str
            )
        )

        print("\n========== TEST SUMMARY ==========")

        print("Selected function:", result["gemini_function_name"])
        print("Executed MCP tool:", result["mcp_tool_name"])
        print("Execution successful:", result["success"])

        if result["success"]:
            print("\nSUCCESS: Generic MCP executor worked.")
        else:
            print("\nFAILED: MCP returned an execution error.")


if __name__ == "__main__":
    asyncio.run(main())