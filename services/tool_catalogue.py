
from typing import Any


def shorten_description(
    description: str,
    max_chars: int = 240
) -> str:
    """Normalize and shorten a tool description for the LLM catalogue."""

    if not description:
        return "No description provided."

    description = " ".join(description.split())

    if len(description) <= max_chars:
        return description

    shortened = description[:max_chars].rsplit(" ", 1)[0]

    return shortened.rstrip(".,;: ") + "..."


def build_tool_catalogue(
    registry: dict[str, dict[str, Any]],
    max_description_chars: int = 240,
) -> list[dict[str, str]]:
    """
    Build a compact catalogue from the dynamically discovered MCP registry.

    Original registry entries and full schemas remain unchanged.
    """

    if not isinstance(registry, dict):
        raise TypeError("Registry must be a dictionary.")

    catalogue = []

    for tool_name, tool_details in sorted(registry.items()):

        if not isinstance(tool_details, dict):
            raise TypeError(
                f"Invalid registry entry for tool: {tool_name}"
            )

        description = tool_details.get("description", "")

        catalogue.append({
            "name": tool_name,
            "description": shorten_description(
                str(description),
                max_description_chars,
            ),
        })

    return catalogue


def render_tool_catalogue(
    catalogue: list[dict[str, str]],
) -> str:
    """Render the catalogue as compact text for Gemini."""

    lines = ["Available PostHog capabilities:"]

    for index, tool in enumerate(catalogue, start=1):
        lines.append(
            f"{index}. {tool['name']}: {tool['description']}"
        )

    return "\n".join(lines)
