"""
Second-stage functional evaluation for execute-sql descriptions.

Runs A/B/C against three read-only scenarios:
  1. Standard event trend (typed analytics should be a strong candidate).
  2. Conditional daily aggregation (SQL/HogQL may be useful).
  3. Observability table/schema availability (tests V2's observability guidance).

A = Original description
B = V1 compact description
C = V2 compact description

Run from repository root:
    python -m scripts.experiment_description_ab_extended

This script reuses the existing progressive agent, Schema Broker, Adapter,
Gemini Client, MCP connection and MCP Executor. It changes only the
execute-sql description in a deep-copied registry at runtime.
"""

import asyncio
import copy
import json
import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from services.tool_registry_cache import get_tool_registry
from scripts.experiment_compact_descriptions import COMPACT_DESCRIPTION
from scripts.experiment_compact_descriptions_v2 import COMPACT_DESCRIPTION_V2
import services.progressive_agent_service as progressive_agent_service


TARGET_TOOL = "execute-sql"

VARIANTS = {
    "A_ORIGINAL": None,
    "B_V1": COMPACT_DESCRIPTION,
    "C_V2": COMPACT_DESCRIPTION_V2,
}

TEST_CASES = [
    {
        "id": "T1_STANDARD_TREND",
        "category": "standard_analytics",
        "question": (
            "For the event subscription_purchased, show the daily event "
            "count for the last 30 days and the total count for that period."
        ),
        "purpose": (
            "Check whether the agent chooses an appropriate typed analytics "
            "capability for a standard event trend."
        ),
    },
    {
        "id": "T2_CONDITIONAL_AGGREGATION",
        "category": "sql_specific_analytics",
        "question": (
            "For subscription_purchased events in the last 30 days, return "
            "only days with at least 2 purchases. Show the date, purchase "
            "count, and unique distinct_id count for each qualifying day, "
            "ordered by date."
        ),
        "purpose": (
            "Test a conditional daily aggregation with a threshold, where "
            "SQL/HogQL may be useful. The agent must verify the event schema."
        ),
    },
    {
        "id": "T3_OBSERVABILITY_SCHEMA",
        "category": "observability_schema_discovery",
        "question": (
            "Check whether the following observability data sources are "
            "available in this PostHog project: logs, posthog.trace_spans, "
            "posthog.metrics, and posthog.ai_events. Use schema discovery "
            "before querying. Report which tables and relevant columns are "
            "actually available. Do not run a broad data query and do not "
            "invent missing tables or columns."
        ),
        "purpose": (
            "Test whether the description's observability guidance improves "
            "schema discovery and avoids assumptions about table availability."
        ),
    },
]


class CaptureHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.INFO)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.messages.append(record.getMessage())
        except Exception:
            pass


def extract_summary(messages: list[str]) -> dict[str, Any] | None:
    for message in reversed(messages):
        if message.startswith("PROGRESSIVE AGENT SUMMARY:"):
            try:
                return json.loads(message.split(":", 1)[1].strip())
            except json.JSONDecodeError:
                return None
    return None


def extract_schema_tools(messages: list[str]) -> list[str]:
    selected: list[str] = []
    for message in messages:
        if "SCHEMA BROKER |" not in message:
            continue
        match = re.search(r"Selected=(\[.*?\])", message)
        if not match:
            continue
        names = re.findall(r"'([^']+)'", match.group(1))
        for name in names:
            if name not in selected:
                selected.append(name)
    return selected


def extract_function_requests(messages: list[str]) -> list[str]:
    requests = []
    for message in messages:
        match = re.search(
            r"FUNCTION REQUEST \| Round=\d+ \| Name=([^\s|]+)",
            message,
        )
        if match:
            requests.append(match.group(1))
    return requests


def extract_mcp_executions(messages: list[str]) -> list[dict[str, Any]]:
    executions = []
    for message in messages:
        if "MCP EXECUTION COMPLETE |" not in message:
            continue
        function_match = re.search(r"Function=([^|]+)", message)
        duration_match = re.search(r"Duration=([0-9.]+)s", message)
        success_match = re.search(r"Success=([^|]+)", message)
        executions.append({
            "function": function_match.group(1).strip() if function_match else None,
            "duration_seconds": float(duration_match.group(1)) if duration_match else None,
            "success": success_match.group(1).strip() if success_match else None,
        })
    return executions


async def run_case_variant(
    case: dict[str, str],
    label: str,
    description: str | None,
    base_registry: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    variant_registry = copy.deepcopy(base_registry)

    if TARGET_TOOL not in variant_registry:
        raise RuntimeError(f"{TARGET_TOOL} not found in registry.")

    original_description = variant_registry[TARGET_TOOL].get("description", "")
    if not isinstance(original_description, str):
        raise TypeError(f"{TARGET_TOOL} description is not a string.")

    if description is not None:
        variant_registry[TARGET_TOOL]["description"] = description

    async def get_variant_registry():
        return copy.deepcopy(variant_registry)

    original_get_registry = progressive_agent_service.get_tool_registry
    capture = CaptureHandler()
    agent_logger = logging.getLogger("progressive_agent")
    agent_logger.addHandler(capture)

    started = asyncio.get_running_loop().time()
    answer = None
    error = None

    try:
        progressive_agent_service.get_tool_registry = get_variant_registry
        print("\n" + "-" * 78)
        print(f"{case['id']} | {label}")
        print(case["question"])
        answer = await progressive_agent_service.ask_posthog_progressive(
            case["question"]
        )
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        print(f"[Experiment] Run failed: {error}")
    finally:
        progressive_agent_service.get_tool_registry = original_get_registry
        agent_logger.removeHandler(capture)

    elapsed = asyncio.get_running_loop().time() - started

    return {
        "test_id": case["id"],
        "category": case["category"],
        "purpose": case["purpose"],
        "variant": label,
        "question": case["question"],
        "description_characters": len(variant_registry[TARGET_TOOL]["description"]),
        "answer": answer,
        "error": error,
        "metrics": extract_summary(capture.messages) or {},
        "schema_tools_selected": extract_schema_tools(capture.messages),
        "gemini_function_requests": extract_function_requests(capture.messages),
        "mcp_executions": extract_mcp_executions(capture.messages),
        "elapsed_seconds_wall_clock": round(elapsed, 2),
    }


async def main() -> None:
    print("=" * 78)
    print("POSTHOG DESCRIPTION FUNCTIONAL EVALUATION — STAGE 2")
    print("=" * 78)
    print("Runs: 3 scenarios x 3 descriptions = 9 agent runs.")
    print("This makes live Gemini API calls and read-only PostHog requests.")
    print("The production progressive-agent source is not modified.")

    base_registry = await get_tool_registry()
    if not isinstance(base_registry, dict):
        raise TypeError("Expected a dictionary registry.")
    if TARGET_TOOL not in base_registry:
        raise RuntimeError(f"{TARGET_TOOL} not found in registry.")

    print(f"Discovered tools: {len(base_registry)}")
    results = []

    # Counterbalanced ordering reduces (but does not eliminate) time/order bias.
    run_order = [
        ("A_ORIGINAL", "B_V1", "C_V2"),
        ("B_V1", "C_V2", "A_ORIGINAL"),
        ("C_V2", "A_ORIGINAL", "B_V1"),
    ]

    description_by_label = VARIANTS

    for case, order in zip(TEST_CASES, run_order):
        for label in order:
            result = await run_case_variant(
                case=case,
                label=label,
                description=description_by_label[label],
                base_registry=base_registry,
            )
            results.append(result)

    output_dir = Path("logs")
    output_dir.mkdir(exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_path = output_dir / f"description_ab_extended_{timestamp}.json"

    report = {
        "experiment": "execute_sql_description_functional_evaluation",
        "created_at_local": datetime.now().astimezone().isoformat(),
        "target_tool": TARGET_TOOL,
        "test_cases": TEST_CASES,
        "run_order": [list(order) for order in run_order],
        "results": results,
        "evaluation_guidance": [
            "Compare actual prompt tokens, output tokens, API requests and elapsed time.",
            "Compare selected schemas and actual MCP executions against each scenario's intent.",
            "Check answers for factual correctness and unsupported claims.",
            "For observability, an unavailable table is a valid finding if schema discovery supports it.",
            "Do not infer semantic correctness from a successful API or MCP status alone.",
            "The test uses rolling 30-day windows; runs are sequential and may have slightly different boundaries.",
        ],
    }

    with report_path.open("w", encoding="utf-8") as file:
        json.dump(report, file, indent=2, ensure_ascii=False, default=str)

    print("\n" + "=" * 78)
    print("STAGE 2 SUMMARY")
    print("=" * 78)
    for result in results:
        metrics = result["metrics"]
        print(
            f"{result['test_id']} | {result['variant']} | "
            f"input={metrics.get('input_tokens', 'n/a')} | "
            f"output={metrics.get('output_tokens', 'n/a')} | "
            f"Gemini calls={metrics.get('gemini_api_requests', 'n/a')} | "
            f"MCP calls={metrics.get('mcp_executions', 'n/a')} | "
            f"error={result['error']}"
        )

    print("\nDetailed report:", report_path.resolve())
    print("Review correctness and tool choice before selecting a production candidate.")


if __name__ == "__main__":
    asyncio.run(main())
