import re
from typing import Any


SUPPORTED_TYPES = {
    "object",
    "array",
    "string",
    "integer",
    "number",
    "boolean",
}


def resolve_reference(ref: str, root_schema: dict) -> dict:
    """Resolve local JSON Schema references."""

    if not ref.startswith("#/"):
        raise ValueError(
            f"External schema reference not supported: {ref}"
        )

    current = root_schema

    for part in ref[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        current = current[part]

    return current


def add_description(existing: str, additional: str) -> str:
    """Combine schema descriptions without losing existing information."""

    if existing:
        return f"{existing}\n\n{additional}"

    return additional


def convert_enum(schema: dict, result: dict) -> None:
    """
    Convert enum and const values.

    Gemini FunctionDeclaration's standard Schema enum expects strings.
    Numeric enum constraints are therefore represented as descriptions
    while preserving the original integer/number field type.
    """

    if "const" in schema:
        enum_values = [schema["const"]]

    elif "enum" in schema:
        enum_values = schema["enum"]

    else:
        return

    if not isinstance(enum_values, list):
        raise ValueError("Enum must be a list")

    if all(isinstance(value, str) for value in enum_values):
        result["enum"] = enum_values
        return

    if all(
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        for value in enum_values
    ):
        allowed_values = ", ".join(
            str(value) for value in enum_values
        )

        result["description"] = add_description(
            result.get("description", ""),
            f"Allowed numeric values: {allowed_values}. "
            "Use one of these values."
        )

        return

    raise ValueError(
        f"Unsupported mixed enum values: {enum_values}"
    )


def convert_union(alternatives: list, root_schema: dict) -> dict:
    """
    Convert anyOf/oneOf alternatives into Gemini-compatible anyOf.

    Nullable alternatives are represented using nullable=True.
    """

    converted = []
    nullable = False

    for alternative in alternatives:

        if alternative.get("type") == "null":
            nullable = True
            continue

        converted.append(
            convert_schema(alternative, root_schema)
        )

    if not converted:
        raise ValueError(
            "Union contains no non-null alternatives"
        )

    if len(converted) == 1:
        result = converted[0]

    else:
        result = {
            "anyOf": converted
        }

    if nullable:
        result["nullable"] = True

    return result


def convert_schema(
    schema: dict,
    root_schema: dict | None = None
) -> dict:
    """
    Convert PostHog JSON Schema into Gemini function declaration schema.

    Supports:
    - Objects
    - Arrays
    - Primitive types
    - Nested anyOf
    - oneOf (normalized to anyOf)
    - Nullable fields
    - Local $ref
    - String enums
    - Numeric enums represented through descriptions
    - const values
    """

    if not isinstance(schema, dict):
        raise ValueError("Schema must be a dictionary")

    if root_schema is None:
        root_schema = schema

    # Resolve local references.
    if "$ref" in schema:

        referenced = resolve_reference(
            schema["$ref"],
            root_schema
        )

        return convert_schema(referenced, root_schema)

    if "allOf" in schema:
        raise ValueError(
            "allOf is not currently supported by this adapter"
        )

    # Handle anyOf and oneOf.
    union_key = None

    if "anyOf" in schema:
        union_key = "anyOf"

    elif "oneOf" in schema:
        union_key = "oneOf"

    if union_key:

        result = convert_union(
            schema[union_key],
            root_schema
        )

        if schema.get("description"):
            result["description"] = add_description(
                result.get("description", ""),
                schema["description"]
            )

        return result

    schema_type = schema.get("type")

    # Handle type unions such as ["string", "null"].
    if isinstance(schema_type, list):

        alternatives = []

        for item in schema_type:

            branch = {
                key: value
                for key, value in schema.items()
                if key not in (
                    "type",
                    "description",
                    "nullable"
                )
            }

            branch["type"] = item

            alternatives.append(branch)

        result = convert_union(
            alternatives,
            root_schema
        )

        if schema.get("description"):
            result["description"] = add_description(
                result.get("description", ""),
                schema["description"]
            )

        return result

    # Infer object type when properties are present.
    if schema_type is None and "properties" in schema:
        schema_type = "object"

    if schema_type not in SUPPORTED_TYPES:
        raise ValueError(
            f"Unsupported or missing schema type: {schema_type}"
        )

    result = {
        "type": schema_type
    }

    if schema.get("description"):
        result["description"] = schema["description"]

    if schema.get("format"):
        result["format"] = schema["format"]

    if schema.get("nullable") is True:
        result["nullable"] = True

    # Handle enum and const, including numeric values.
    convert_enum(schema, result)

    # Object schema.
    if schema_type == "object":

        properties = schema.get("properties", {})

        result["properties"] = {
            name: convert_schema(
                property_schema,
                root_schema
            )
            for name, property_schema in properties.items()
        }

        required = schema.get("required", [])

        if required:
            result["required"] = required

    # Array schema.
    elif schema_type == "array":

        if "items" not in schema:
            raise ValueError(
                "Array schema is missing items"
            )

        result["items"] = convert_schema(
            schema["items"],
            root_schema
        )

    return result


def make_gemini_function_name(mcp_name: str) -> str:
    """Convert MCP tool name into a Gemini-safe function name."""

    name = re.sub(
        r"[^a-zA-Z0-9_]",
        "_",
        mcp_name
    )

    if not name or not re.match(r"^[a-zA-Z_]", name):
        name = f"tool_{name}"

    return name


def build_gemini_tool_declarations(registry: dict) -> dict:
    """
    Convert discovered MCP tools into Gemini function declarations.

    Returns:
        declarations: Gemini-compatible declarations
        name_map: Gemini function name -> original MCP tool name
        errors: Conversion errors
    """

    declarations = []
    name_map = {}
    errors = []

    for mcp_name, tool_info in registry.items():

        try:

            gemini_name = make_gemini_function_name(
                mcp_name
            )

            if gemini_name in name_map:
                raise ValueError(
                    f"Gemini function name collision: {gemini_name}"
                )

            input_schema = tool_info.get("input_schema") or {}

            parameters = convert_schema(input_schema)

            declaration = {
                "name": gemini_name,
                "description": tool_info.get("description", ""),
                "parameters": parameters
            }

            declarations.append(declaration)

            name_map[gemini_name] = mcp_name

        except Exception as exc:

            errors.append({
                "tool": mcp_name,
                "error": str(exc)
            })

    return {
        "declarations": declarations,
        "name_map": name_map,
        "errors": errors
    }