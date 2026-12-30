
import asyncio
import json
from pathlib import Path

from services.tool_registry_cache import get_tool_registry


REPORT_PATH = Path("logs/compact_description_v2_report.json")

# Each checkpoint contains alternative terms that may indicate
# the concept is covered. A match is NOT proof of semantic equivalence.
AUDIT_CHECKS = {
    "SQL versus typed analytics tools": [
        ["query-trends", "query-funnel", "query-retention"],
        ["typed analytics", "custom analytics"],
    ],
    "Data catalog discovery": [
        ["metric-list", "metric-describe"],
        ["data-catalog-metric-run"],
        ["noncanonical", "non-canonical"],
    ],
    "Schema discovery": [
        ["read-data-schema"],
        ["information_schema.tables", "information_schema"],
        ["columns", "relationships", "data_types"],
    ],
    "Schema connection limitations": [
        ["connectionId", "connection id"],
        ["certification"],
    ],
    "HogQL syntax differences": [
        ["count()", "count(*)"],
        ["uniq(person_id)", "distinct_id"],
        ["lagInFrame", "leadInFrame"],
        ["splitByChar", "splitByString"],
    ],
    "JOIN restrictions": [
        ["cross join", "cross join"],
        ["inequality", "join conditions"],
        ["where clause", "where"],
    ],
    "Document embedding constraints": [
        ["model_name"],
        ["text-embedding-3-small", "1536"],
        ["text-embedding-3-large", "3072"],
        ["cosineDistance", "embedText"],
    ],
    "Materialized view freshness": [
        ["last refresh", "refresh information"],
        ["incomplete data", "refresh day"],
        ["underlying source", "source"],
    ],
    "Query performance": [
        ["timestamp", "time range"],
        ["high-cardinality", "cardinality"],
        ["selective filters", "select only"],
    ],
    "Result limits and pagination": [
        ["100 rows", "100"],
        ["500 rows", "500"],
        ["keyset pagination"],
        ["50000", "50,000"],
    ],
    "Memory failure recovery": [
        ["retry once", "retry"],
        ["parallel retries", "parallel"],
        ["distinct counts"],
    ],
    "SQL editor and API constraints": [
        ["sql editor", "sql editor insight"],
        ["offset", "personal api keys"],
    ],
    "Observability data-plane guidance": [
        ["posthog.ai_events", "ai_events"],
        ["trace_spans", "posthog.metrics"],
    ],
    "Large result handling": [
        ["large json", "trace fields"],
        ["narrow", "filter"],
    ],
}


def normalize(text):
    return " ".join(str(text).lower().split())


def evaluate_check(description, groups):
    """
    Every group must have at least one matching alternative.
    This is a basic keyword check, not semantic verification.
    """
    normalized = normalize(description)

    group_results = []

    for alternatives in groups:
        matched = [
            term for term in alternatives
            if normalize(term) in normalized
        ]

        group_results.append({
            "alternatives": alternatives,
            "matched": matched,
            "passed": bool(matched),
        })

    return {
        "passed": all(item["passed"] for item in group_results),
        "groups": group_results,
    }


async def main():
    print("=" * 70)
    print("COMPACT DESCRIPTION V2 - SEMANTIC COVERAGE AUDIT")
    print("=" * 70)

    if not REPORT_PATH.exists():
        raise FileNotFoundError(
            f"V2 report not found: {REPORT_PATH.resolve()}"
        )

    with REPORT_PATH.open("r", encoding="utf-8") as file:
        report = json.load(file)

    v2_description = report.get("v2_description")

    if not v2_description:
        raise ValueError("V2 description missing from experiment report.")

    print("\nRetrieving original PostHog MCP description...")

    registry = await get_tool_registry()

    execute_sql = registry.get("execute-sql")

    if not execute_sql:
        raise RuntimeError("execute-sql not found in tool registry.")

    original_description = execute_sql.get("description", "")

    if not original_description:
        raise RuntimeError("Original description is empty.")

    print(f"Original description: {len(original_description):,} chars")
    print(f"V2 description      : {len(v2_description):,} chars")

    results = {}

    print("\n--- COVERAGE CHECKS ---")

    for name, groups in AUDIT_CHECKS.items():
        result = evaluate_check(v2_description, groups)
        results[name] = result

        status = "REVIEW" if result["passed"] else "GAP"
        print(f"[{status}] {name}")

        for group in result["groups"]:
            if not group["passed"]:
                print(
                    "    Missing keyword group:",
                    ", ".join(group["alternatives"])
                )

    passed = sum(
        1 for result in results.values()
        if result["passed"]
    )

    total = len(results)

    print("\n--- AUDIT SUMMARY ---")
    print(f"Passed keyword checks: {passed}/{total}")
    print(f"Needs review        : {total - passed}/{total}")

    print("\nIMPORTANT:")
    print("Passing keyword checks does not prove semantic equivalence.")
    print("Manually inspect the original and V2 instructions before integration.")

    output = {
        "audit": "compact_description_v2",
        "tool": "execute-sql",
        "original_chars": len(original_description),
        "v2_chars": len(v2_description),
        "checks_passed": passed,
        "checks_total": total,
        "results": results,
        "semantic_equivalence_proven": False,
        "production_modified": False,
        "gemini_api_called": False,
    }

    output_dir = Path("logs")
    output_dir.mkdir(exist_ok=True)

    output_path = output_dir / "compact_description_v2_audit.json"

    with output_path.open("w", encoding="utf-8") as file:
        json.dump(output, file, indent=2, ensure_ascii=False)

    print(f"\nAudit report saved to: {output_path.resolve()}")


if __name__ == "__main__":
    asyncio.run(main())
