
import asyncio
import json
from pathlib import Path

from services.tool_registry_cache import get_tool_registry


COMPACT_DESCRIPTION_V2 = """
Executes HogQL queries against PostHog data. HogQL is PostHog's SQL dialect
based on ClickHouse SQL.

WHEN TO USE
- Use for custom analytics, complex calculations, aggregations, joins,
  CTEs, window functions, data warehouse queries, and entity discovery.
- Use typed analytics tools when suitable:
  query-trends, query-funnel, query-retention, query-stickiness,
  query-paths, and query-lifecycle.
- Do not use SQL unnecessarily when a typed analytics tool directly
  supports the requested analysis.

DATA CATALOG AND GOVERNED METRICS
- Before independently calculating a metric, check the data catalog.
- Use metric-list to search by metric name, acronym, or relevant words.
- If no suitable match is found, call metric-list without a search term
  and inspect every returned page.
- Use metric-describe to inspect candidate metrics.
- Use data-catalog-metric-run for an approved, non-drifted matching metric.
- If no approved matching metric exists, calculate it from source data
  and clearly identify it as a noncanonical calculation.
- If catalog access is unavailable because of missing permissions or
  scope, explain that the catalog could not be checked. Do not assume
  that no metric exists.

SCHEMA DISCOVERY AND VERIFICATION
- Never guess table names, column names, or relationships.
- Use read-data-schema to discover PostHog events, properties,
  and property values.
- Use system.information_schema.tables, columns, relationships,
  and data_types when appropriate.
- Verify the actual table and column names before writing SQL.
- Different data surfaces expose different schema information.
- For direct connectionId queries, use supported tables, columns,
  and data_types metadata. Do not assume relationships or certification
  metadata are available for that connection.
- Do not query unsupported metadata fields.

QUERY EXPLORATION AND PERFORMANCE
- Start with a narrow time range and selective filters.
- Filter events by timestamp whenever applicable.
- Select only the columns required for the analysis.
- Avoid selecting entire properties objects when individual properties
  are sufficient.
- Avoid unbounded high-cardinality GROUP BY operations.
- Reduce scanned data before adding complex joins or aggregations.
- Use explicit aliases and descriptive column names.
- Do not end HogQL statements with semicolons.
- Verify assumptions with small exploratory queries before building
  complex queries.

HOGQL SYNTAX AND QUERY RULES
- HogQL is not identical to standard SQL. Verify function and syntax
  compatibility instead of assuming standard SQL behaviour.
- Use count() instead of count(*).
- Use uniq(person_id) for unique people rather than uniq(distinct_id)
  when measuring unique persons.
- Use toInt() and toFloat() instead of unsupported ClickHouse-specific
  conversion variants such as toInt32() or toFloat32().
- Use lagInFrame() and leadInFrame() instead of LAG() and LEAD().
  Specify an appropriate frame, such as
  ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING.
- Use bitmapCardinality() instead of cardinality(bitmap).
- Use splitByChar() or splitByString() instead of split().
- Use toStartOfWeek(timestamp, 1) for a Monday-start week.
- Apply coalesce() before array functions when nullable values
  could cause errors.
- Do not use inequality operators (>, <, >=, <=) inside JOIN conditions.
  For inequality matching, use CROSS JOIN and place the inequality
  in the WHERE clause.
- Place WHERE filters after the JOIN clauses.

DOCUMENT EMBEDDINGS
- Document embedding data is partitioned by model_name.
- Every query must filter to exactly one model_name.
- Do not use IN to query multiple embedding models together.
- Supported embedding dimensions include:
  text-embedding-3-small: 1536
  text-embedding-3-large: 3072
- Use the appropriate embedText and cosineDistance functions.
- Follow the relevant PostHog documentation for embedding-specific
  metadata and deduplication requirements.

MATERIALIZED VIEWS AND DATA FRESHNESS
- Certification does not guarantee that a materialized view is current.
- Check the view's last refresh information and any freshness warnings.
- The refresh day may contain incomplete data.
- Use the materialized view only for periods covered by its refresh.
- Query the underlying source when the requested period requires
  more recent data.
- Communicate the last refresh date when it affects the answer.


OBSERVABILITY DATA-PLANE
- PostHog observability data may be available through tables such as
  logs, posthog.trace_spans, posthog.metrics, and posthog.ai_events.
- Verify table and column availability using schema discovery before
  querying these data sources.
- For AI traces, avoid retrieving unnecessarily large trace fields.
  Select or filter the required fields.
- When correlating logs, traces, and metrics, use trace/span identifiers
  and appropriate time filters where available.
- For span-anchored correlation, start from relevant spans and join
  or correlate the associated signals using verified relationships.



RESULT SIZE AND PAGINATION
- Normal query results are generally limited to 100 rows by default.
- Use an appropriate LIMIT, up to 500 rows for normal query results.
- Use keyset pagination for larger result sets where supported.
- SQL editor insight queries have a separate higher result limit,
  which may be up to 50000 rows.
- Avoid OFFSET in SQL sent to /api/projects/:id/query/ when using
  personal API keys.
- Do not return unnecessarily large JSON or trace fields. Narrow
  or filter large fields before retrieving them.

RECOVERING FROM QUERY OR MEMORY FAILURES
- For temporary capacity or memory failures, wait and retry once.
- Do not launch repeated parallel retries.
- Narrow the time range or reduce the scanned data.
- Reduce join inputs or grouping cardinality only when doing so
  preserves the intended calculation.
- Split queries into non-overlapping time windows only when their
  results can be combined correctly.
- Never sum distinct counts from separate windows as if they were
  additive.

CORRECTNESS
- Preserve the user's requested time range, filters, project scope,
  and metric definition.
- Do not silently change the meaning of a calculation to make a query
  execute successfully.
- Distinguish observed results from assumptions and derived metrics.
- If schema, permissions, or data limitations prevent a reliable
  answer, explain the limitation.
"""


# These are manual review checkpoints, not automated proof of equivalence.
REVIEW_CHECKS = [
    "SQL versus typed analytics tool selection",
    "Data catalog metric discovery and execution workflow",
    "Schema discovery and verification",
    "HogQL syntax and function differences",
    "JOIN inequality restrictions",
    "Document embedding model constraints",
    "Materialized view freshness",
    "Query performance and filtering",
    "Result limits and pagination",
    "Memory failure recovery",
    "Metric and result correctness",
]


def get_value(obj, key, default=None):
    """Read a field from either a dictionary or an object."""
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


async def main():
    print("=" * 70)
    print("COMPACT DESCRIPTION V2 EXPERIMENT")
    print("=" * 70)

    print("\nDiscovering PostHog MCP tool registry...")
    registry = await get_tool_registry()

    # Support either a list or a dictionary-based registry.
    if isinstance(registry, dict):
        tools = registry.get("tools", registry)
        if isinstance(tools, dict):
            tool_list = list(tools.values())
        else:
            tool_list = list(tools)
    else:
        tool_list = list(registry)

    execute_sql = next(
        (
            tool for tool in tool_list
            if get_value(tool, "name") == "execute-sql"
        ),
        None,
    )

    if execute_sql is None:
        raise RuntimeError(
            "Could not find execute-sql in the discovered MCP registry."
        )

    original_description = get_value(
        execute_sql, "description", ""
    ) or ""

    v1_chars = 1571
    original_chars = len(original_description)
    v2_chars = len(COMPACT_DESCRIPTION_V2)

    original_tokens = round(original_chars / 4)
    v1_tokens = round(v1_chars / 4)
    v2_tokens = round(v2_chars / 4)

    reduction = (
        (original_chars - v2_chars) / original_chars * 100
        if original_chars else 0
    )

    print("\n--- SIZE COMPARISON ---")
    print(f"Original description : {original_chars:,} characters")
    print(f"V1 compact description: {v1_chars:,} characters")
    print(f"V2 compact description: {v2_chars:,} characters")

    print("\n--- ESTIMATED TOKEN COMPARISON ---")
    print(f"Original: {original_tokens:,} tokens")
    print(f"V1      : {v1_tokens:,} tokens")
    print(f"V2      : {v2_tokens:,} tokens")

    print("\n--- V2 REDUCTION ---")
    print(f"Character reduction against original: {reduction:.2f}%")

    print("\n--- MANUAL REVIEW CHECKLIST ---")
    for item in REVIEW_CHECKS:
        print(f"[ ] {item}")

    report = {
        "experiment": "compact_description_v2",
        "tool": "execute-sql",
        "original_description_chars": original_chars,
        "v1_description_chars": v1_chars,
        "v2_description_chars": v2_chars,
        "estimated_tokens": {
            "original": original_tokens,
            "v1": v1_tokens,
            "v2": v2_tokens,
        },
        "character_reduction_percent": round(reduction, 2),
        "review_checkpoints": REVIEW_CHECKS,
        "v2_description": COMPACT_DESCRIPTION_V2,
        "production_modified": False,
        "gemini_api_called": False,
    }

    output_dir = Path("logs")
    output_dir.mkdir(exist_ok=True)

    report_path = output_dir / "compact_description_v2_report.json"

    with report_path.open("w", encoding="utf-8") as file:
        json.dump(report, file, indent=2, ensure_ascii=False)

    print("\n--- REPORT ---")
    print(f"Report saved to: {report_path.resolve()}")
    print("\nExperiment completed.")
    print("No Gemini API calls were made.")
    print("No original MCP tool descriptions were modified.")


if __name__ == "__main__":
    asyncio.run(main())
