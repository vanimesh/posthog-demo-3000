from typing import Any


def to_plain_data(value: Any) -> Any:
    """
    Convert MCP SDK objects into ordinary Python data
    so results can be passed to Gemini or serialized as JSON.
    """

    if hasattr(value, "model_dump"):
        return value.model_dump(
            by_alias=True,
            exclude_none=True
        )

    if isinstance(value, dict):
        return {
            key: to_plain_data(item)
            for key, item in value.items()
        }

    if isinstance(value, list):
        return [
            to_plain_data(item)
            for item in value
        ]

    if isinstance(value, tuple):
        return [
            to_plain_data(item)
            for item in value
        ]

    if isinstance(value, (str, int, float, bool)) or value is None:
        return value

    return str(value)


async def execute_mcp_tool(
    mcp_client,
    gemini_function_name: str,
    arguments: dict,
    name_map: dict
) -> dict:
    """
    Execute any registered MCP tool selected by Gemini.

    gemini_function_name:
        Function name returned by Gemini.

    arguments:
        Arguments returned by Gemini.

    name_map:
        Gemini function name -> original MCP tool name.
    """

    # 1. Validate function name.
    if not isinstance(gemini_function_name, str):
        raise TypeError("Function name must be a string")

    if gemini_function_name not in name_map:
        raise ValueError(
            f"Unknown Gemini function: {gemini_function_name}"
        )

    # 2. Resolve original MCP tool name.
    mcp_tool_name = name_map[gemini_function_name]

    # 3. Validate arguments.
    if arguments is None:
        arguments = {}

    if not isinstance(arguments, dict):
        raise TypeError(
            "MCP tool arguments must be a dictionary"
        )

    # 4. Execute dynamically.
    print(f"Executing MCP tool: {mcp_tool_name}")

    result = await mcp_client.call_tool(
        mcp_tool_name,
        arguments
    )

    # 5. Normalize result.
    is_error = bool(
        getattr(result, "is_error", False)
    )

    structured_content = to_plain_data(
        getattr(result, "structured_content", None)
    )

    content = to_plain_data(
        getattr(result, "content", [])
    )

    return {
        "success": not is_error,
        "gemini_function_name": gemini_function_name,
        "mcp_tool_name": mcp_tool_name,
        "is_error": is_error,
        "structured_content": structured_content,
        "content": content
    }