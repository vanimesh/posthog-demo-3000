
from typing import Any

from services.tool_adapter import build_gemini_tool_declarations


def get_gemini_schemas_for_tools(
    registry: dict[str, dict[str, Any]],
    requested_tool_names: list[str],
) -> dict[str, Any]:
    """
    Retrieve and convert only the requested MCP tool schemas.

    This function does not execute MCP tools.
    It only prepares Gemini-compatible function declarations.
    """

    if not isinstance(registry, dict):
        raise TypeError("Registry must be a dictionary.")

    if not isinstance(requested_tool_names, list):
        raise TypeError("Requested tool names must be a list.")

    # Validate and remove duplicate names while preserving order.
    unique_names = []

    for name in requested_tool_names:
        if not isinstance(name, str) or not name.strip():
            raise ValueError(
                "Every requested tool name must be a non-empty string."
            )

        if name not in unique_names:
            unique_names.append(name)

    selected_registry = {}
    unknown_tools = []

    # Select only the schemas requested by Gemini.
    for tool_name in unique_names:
        if tool_name in registry:
            selected_registry[tool_name] = registry[tool_name]
        else:
            unknown_tools.append(tool_name)

    # Convert the selected schemas using the existing adapter.
    adapter_result = build_gemini_tool_declarations(
        selected_registry
    )

    declarations = adapter_result["declarations"]
    name_map = adapter_result["name_map"]
    errors = adapter_result["errors"]

    return {
        "requested_tools": unique_names,
        "selected_tools": list(selected_registry.keys()),
        "unknown_tools": unknown_tools,
        "declarations": declarations,
        "name_map": name_map,
        "errors": errors,
        "schema_count": len(declarations),
    }
