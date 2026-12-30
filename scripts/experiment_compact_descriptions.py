
import asyncio

from services.tool_registry_cache import get_tool_registry


TARGET_TOOL = "execute-sql"

# Initial compact candidate.
# We will refine this after reviewing the comparison.
COMPACT_DESCRIPTION = """
Executes HogQL, PostHog's SQL variant based on ClickHouse SQL.

WHEN TO USE:
Use this tool for:
- Searching or listing PostHog entities such as insights,
  dashboards, cohorts, feature flags, experiments and surveys.
- Custom calculations, multi-event joins, complex aggregations,
  CTEs, window functions and data warehouse joins.
- Running or adapting existing SQL supplied by the user.

WHEN NOT TO USE:
For standard product analytics, prefer the matching typed
PostHog query tool whenever it supports the requested calculation:
query-trends, query-funnel, query-retention, query-stickiness,
query-paths or query-lifecycle.
Do not use SQL to approximate their standard calculation rules.

SCHEMA DISCOVERY:
Never guess table or column names.
Use read-data-schema to verify events and event properties.
For SQL tables, discover the live schema through
system.information_schema before querying unfamiliar tables.
Verify columns and relationships before using them.

QUERY GUIDELINES:
- HogQL is not identical to standard SQL.
- Use valid HogQL syntax and supported ClickHouse functions.
- Keep timestamp filters and other selective filters appropriate
  to the query.
- Start with a narrow time range when exploring unfamiliar data.
- Avoid selecting unnecessary columns or returning excessive rows.
- Respect project and team scoping.

For governed business metrics, check the PostHog data catalog
for an approved metric before deriving a new calculation.

Return results based on the actual query output. Never invent
tables, columns, events, properties or results.
"""


def estimate_tokens(character_count: int) -> int:
    """
    Rough English-text estimate only.
    Actual Gemini token counts must be measured separately.
    """
    return round(character_count / 4)


async def main():
    registry = await get_tool_registry()

    if TARGET_TOOL not in registry:
        print(f"ERROR: {TARGET_TOOL} not found in registry.")
        print("Available tools:")
        for name in registry:
            print(f" - {name}")
        return

    tool = registry[TARGET_TOOL]

    if not isinstance(tool, dict):
        print("ERROR: Unexpected registry entry format.")
        print(f"Entry type: {type(tool).__name__}")
        return

    original_description = tool.get("description")

    if not isinstance(original_description, str):
        print("ERROR: Description field not found.")
        print("Registry entry keys:", list(tool.keys()))
        return

    original_chars = len(original_description)
    compact_chars = len(COMPACT_DESCRIPTION)

    saved_chars = original_chars - compact_chars
    reduction = (
        saved_chars / original_chars * 100
        if original_chars else 0
    )

    print("\n========== DESCRIPTION COMPARISON ==========")

    print(f"Tool: {TARGET_TOOL}")

    print("\nOriginal description:")
    print(f"Characters: {original_chars:,}")
    print(
        f"Estimated tokens: "
        f"{estimate_tokens(original_chars):,}"
    )

    print("\nCompact candidate:")
    print(f"Characters: {compact_chars:,}")
    print(
        f"Estimated tokens: "
        f"{estimate_tokens(compact_chars):,}"
    )

    print("\nPotential reduction:")
    print(f"Characters saved: {saved_chars:,}")
    print(f"Estimated reduction: {reduction:.2f}%")

    print("\n========== COMPACT CANDIDATE ==========")
    print(COMPACT_DESCRIPTION)

    print("\nNOTE:")
    print("This is a comparison experiment only.")
    print("The original MCP registry remains unchanged.")
    print("Actual Gemini token savings have not yet been measured.")


if __name__ == "__main__":
    asyncio.run(main())
