import asyncio
import json

from services.mcp_client import posthog_mcp_connection
from services.tool_registry import discover_tool_registry


async def main():

    async with posthog_mcp_connection() as client:

        print("\nConnected to PostHog MCP")

        # Dynamically discover all available tools
        registry = await discover_tool_registry(client)

        print("\n========== DISCOVERED TOOLS ==========")

        for tool_name, tool_info in registry.items():

            schema = tool_info["input_schema"] or {}

            properties = schema.get("properties", {})
            required = schema.get("required", [])

            print("\n" + "=" * 60)

            print("Tool:", tool_name)

            print(
                "Description:",
                tool_info["description"][:200]
            )

            print(
                "Input parameters:",
                list(properties.keys())
            )

            print(
                "Required parameters:",
                required
            )

        print("\n========== REGISTRY SUMMARY ==========")

        print("Total tools:", len(registry))

        print("\nTool names:")

        for name in registry:
            print("-", name)


if __name__ == "__main__":
    asyncio.run(main())