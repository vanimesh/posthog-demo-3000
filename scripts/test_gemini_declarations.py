import asyncio

from google.genai import types

from services.mcp_client import posthog_mcp_connection
from services.tool_registry import discover_tool_registry
from services.tool_adapter import build_gemini_tool_declarations


def convert_to_sdk_declaration(declaration):
    """Convert a declaration dictionary into a Gemini SDK object."""

    return types.FunctionDeclaration(
        name=declaration["name"],
        description=declaration.get("description", ""),
        parameters=declaration.get("parameters")
    )


async def main():

    print("\nConnecting to PostHog MCP...")

    async with posthog_mcp_connection() as client:

        # Step 1: Discover MCP tools.
        registry = await discover_tool_registry(client)

        mcp_tool_names = set(registry.keys())

        print(f"\nMCP tools discovered: {len(mcp_tool_names)}")

        # Step 2: Build Gemini declarations.
        adapter_result = build_gemini_tool_declarations(registry)

        declarations = adapter_result["declarations"]
        name_map = adapter_result["name_map"]
        adapter_errors = adapter_result["errors"]

        print(
            f"Adapter declarations created: {len(declarations)}"
        )

        # Step 3: Validate declarations against Gemini SDK.
        validated_declarations = []
        validation_errors = []

        for declaration in declarations:

            try:

                sdk_declaration = convert_to_sdk_declaration(
                    declaration
                )

                # Validate SDK serialization.
                sdk_declaration.model_dump(
                    by_alias=True,
                    exclude_none=True
                )

                validated_declarations.append(
                    sdk_declaration
                )

            except Exception as exc:

                validation_errors.append({
                    "name": declaration.get("name", "unknown"),
                    "error": str(exc)
                })

        # Step 4: Assemble Gemini Tool.
        gemini_tool = types.Tool(
            function_declarations=validated_declarations
        )

        serialized_tool = gemini_tool.model_dump(
            by_alias=True,
            exclude_none=True
        )

        assembled_declarations = serialized_tool.get(
            "functionDeclarations", []
        )

        # Step 5: Map Gemini names back to original MCP names.
        gemini_tool_names = {
            declaration.name
            for declaration in validated_declarations
        }

        original_mcp_names = {
            name_map[name]
            for name in gemini_tool_names
            if name in name_map
        }

        missing_tools = sorted(
            mcp_tool_names - original_mcp_names
        )

        unexpected_tools = sorted(
            original_mcp_names - mcp_tool_names
        )

        # Step 6: Print concise report.
        print("\n========== GEMINI TOOL ASSEMBLY ==========")
        print("Gemini Tool assembly: SUCCESS")

        print("\n========== FINAL REPORT ==========")

        print(
            f"MCP tools discovered:             {len(mcp_tool_names)}"
        )

        print(
            f"Adapter declarations created:     {len(declarations)}"
        )

        print(
            f"Gemini declarations validated:    {len(validated_declarations)}"
        )

        print(
            f"Gemini declarations assembled:    {len(assembled_declarations)}"
        )

        print(
            f"Adapter conversion errors:        {len(adapter_errors)}"
        )

        print(
            f"SDK validation errors:            {len(validation_errors)}"
        )

        print(
            f"Missing MCP tools:                {len(missing_tools)}"
        )

        print(
            f"Unexpected MCP tools:             {len(unexpected_tools)}"
        )

        if missing_tools:

            print("\nMissing tools:")

            for name in missing_tools:
                print(f"  - {name}")

        if unexpected_tools:

            print("\nUnexpected tools:")

            for name in unexpected_tools:
                print(f"  - {name}")

        if adapter_errors:

            print("\nAdapter errors:")

            for error in adapter_errors:
                print(f"  {error['tool']}: {error['error']}")

        if validation_errors:

            print("\nSDK validation errors:")

            for error in validation_errors:
                print(f"  {error['name']}: {error['error']}")

        print("\n========== RESULT ==========")

        success = (
            len(mcp_tool_names) == len(original_mcp_names)
            and len(validated_declarations) == len(declarations)
            and len(assembled_declarations) == len(declarations)
            and not missing_tools
            and not unexpected_tools
            and not adapter_errors
            and not validation_errors
        )

        if success:
            print("SUCCESS: All discovered MCP tools passed SDK validation.")
        else:
            print("INCOMPLETE: Some tools still need attention.")

        print("\nNote: This validates local SDK construction.")
        print("It does not yet validate acceptance by the live Gemini API.")


if __name__ == "__main__":
    asyncio.run(main())