from typing import Any


def convert_to_dict(value: Any) -> Any:
    """
    Convert MCP/Pydantic objects into normal
    Python dictionaries and lists.
    """

    if hasattr(value, "model_dump"):
        return value.model_dump(
            by_alias=True,
            exclude_none=True
        )

    if isinstance(value, dict):
        return {
            key: convert_to_dict(val)
            for key, val in value.items()
        }

    if isinstance(value, list):
        return [
            convert_to_dict(item)
            for item in value
        ]

    return value


def get_tool_schema(tool):

    schema = getattr(
        tool,
        "input_schema",
        None
    )

    if schema is None:
        schema = getattr(
            tool,
            "inputSchema",
            None
        )

    return convert_to_dict(schema)


async def discover_tool_registry(mcp_client):

    print("Discovering PostHog MCP tools...")

    result = await mcp_client.list_tools()

    registry = {}

    for tool in result.tools:

        registry[tool.name] = {
            "name": tool.name,
            "description": tool.description or "",
            "input_schema": get_tool_schema(tool)
        }

    print(
        f"Successfully discovered "
        f"{len(registry)} tools."
    )

    return registry