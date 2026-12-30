"""
Controlled A/B/C experiment for execute-sql descriptions.

A = Original description
B = V1 compact description
C = V2 compact description

The production progressive agent source is not edited. At runtime, this
script supplies a deep-copied registry to the existing agent function.
The override affects both:
  1. the initial tool catalogue, and
  2. the detailed schema returned by the Schema Broker.

Run from the repository root:
    python -m scripts.experiment_description_ab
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


QUESTION = (
    "How many subscription purchases happened in the last 7 days? "
    "Show the daily breakdown and the total."
)

TARGET_TOOL = "execute-sql"
VARIANTS = {
    "A_ORIGINAL": None,
    "B_V1": COMPACT_DESCRIPTION,
    "C_V2": COMPACT_DESCRIPTION_V2,
}


class CaptureHandler(logging.Handler):
    """Capture agent log records for experiment metrics and tool trace."""

    def __init__(self) -> None:
        super().__init__(level=logging.INFO)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.messages.append(record.getMessage())
        except Exception:
            pass


def extract_summary(messages: list[str]) -> dict[str, Any] | None:
    """Extract the JSON payload logged by the progressive agent."""
    for message in reversed(messages):
        if message.startswith("PROGRESSIVE AGENT SUMMARY:"):
            payload = message.split(":", 1)[1].strip()
            try:
                return json.loads(payload)
            except json.JSONDecodeError:
                return None
    return None


def extract_schema_tools(messages: list[str]) -> list[str]:
    """Read selected MCP tool names from Schema Broker log entries."""
    selected: list[str] = []

    for message in messages:
        if "SCHEMA BROKER |" not in message:
            continue

        match = re.search(r"Selected=(\[.*?\])", message)
        if not match:
            continue

        try:
            names = json.loads(match.group(1).replace("'", '"'))
        except json.JSONDecodeError:
            # Python list repr is normally single-quoted; literal_eval is
            # intentionally avoided here. The tool names are simple strings.
            names = re.findall(r"'([^']+)'", match.group(1))

        for name in names:
            if name not in selected:
                selected.append(name)

    return selected


def extract_function_requests(messages: list[str]) -> list[str]:
    requests: list[str] = []

    for message in messages:
        match = re.search(r"FUNCTION REQUEST \| Round=\d+ \| Name=([^\s|]+)", message)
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


async def run_variant(
    label: str,
    description: str | None,
    base_registry: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Run the existing progressive agent with one isolated registry copy."""

    variant_registry = copy.deepcopy(base_registry)

    if TARGET_TOOL not in variant_registry:
        raise RuntimeError(f"{TARGET_TOOL} not found in the MCP registry.")

    original_description = variant_registry[TARGET_TOOL].get("description", "")
    if not isinstance(original_description, str):
        raise TypeError(f"{TARGET_TOOL} description is not a string.")

    if description is not None:
        variant_registry[TARGET_TOOL]["description"] = description

    effective_description = variant_registry[TARGET_TOOL]["description"]

    async def get_variant_registry():
        # Return a fresh copy so the agent cannot mutate the experiment source.
        return copy.deepcopy(variant_registry)

    original_get_registry = progressive_agent_service.get_tool_registry
    capture = CaptureHandler()
    agent_logger = logging.getLogger("progressive_agent")
    agent_logger.addHandler(capture)

    started = asyncio.get_running_loop().time()
    answer = None
    error = None
    summary = None

    try:
        # Runtime-only dependency override. The production source file remains
        # unchanged and the normal Schema Broker / Adapter / MCP Executor run.
        progressive_agent_service.get_tool_registry = get_variant_registry

        print("\n" + "=" * 78)
        print(f"RUNNING {label}")
        print(f"execute-sql description: {len(effective_description):,} characters")
        print("=" * 78)

        answer = await progressive_agent_service.ask_posthog_progressive(QUESTION)

    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        print(f"[Experiment] {label} failed: {error}")

    finally:
        progressive_agent_service.get_tool_registry = original_get_registry
        agent_logger.removeHandler(capture)

    elapsed = asyncio.get_running_loop().time() - started
    summary = extract_summary(capture.messages)

    return {
        "variant": label,
        "question": QUESTION,
        "description_characters": len(effective_description),
        "catalogue_description_characters": min(len(" ".join(effective_description.split())), 240),
        "answer": answer,
        "error": error,
        "metrics": summary or {},
        "schema_tools_selected": extract_schema_tools(capture.messages),
        "gemini_function_requests": extract_function_requests(capture.messages),
        "mcp_executions": extract_mcp_executions(capture.messages),
        "elapsed_seconds_wall_clock": round(elapsed, 2),
    }


async def main() -> None:
    print("=" * 78)
    print("POSTHOG execute-sql DESCRIPTION A/B/C EXPERIMENT")
    print("=" * 78)
    print("Question:", QUESTION)
    print("Model is read from the existing .env via GeminiClient.")
    print("This experiment makes live Gemini API calls and read-only PostHog queries.")
    print("The production progressive-agent source is not modified.")

    base_registry = await get_tool_registry()

    if not isinstance(base_registry, dict):
        raise TypeError("Expected get_tool_registry() to return a dictionary.")

    if TARGET_TOOL not in base_registry:
        raise RuntimeError(f"{TARGET_TOOL} not found in the discovered registry.")

    print(f"\nRegistry tools discovered: {len(base_registry)}")
    print(
        "Original execute-sql description:",
        f"{len(base_registry[TARGET_TOOL].get('description', '')):,} characters",
    )
    print("V1 description:", f"{len(COMPACT_DESCRIPTION):,} characters")
    print("V2 description:", f"{len(COMPACT_DESCRIPTION_V2):,} characters")

    results = []

    for label, description in VARIANTS.items():
        result = await run_variant(label, description, base_registry)
        results.append(result)

    output_dir = Path("logs")
    output_dir.mkdir(exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_path = output_dir / f"description_ab_comparison_{timestamp}.json"

    report = {
        "experiment": "execute_sql_description_ab_c",
        "created_at_local": datetime.now().astimezone().isoformat(),
        "question": QUESTION,
        "target_tool": TARGET_TOOL,
        "variants": results,
        "notes": [
            "The description override is applied to a deep copy of the registry.",
            "The same override feeds both the initial catalogue and detailed schema declaration.",
            "All other tool descriptions and input schemas are preserved.",
            "The normal progressive agent, Schema Broker, Tool Adapter and MCP Executor are reused.",
            "Actual Gemini usage_metadata token counts are recorded by the progressive agent.",
            "Review answer correctness against the same PostHog date range before choosing a winner.",
            "The question uses a rolling last-seven-days window; run variants close together.",
        ],
    }

    with report_path.open("w", encoding="utf-8") as file:
        json.dump(report, file, indent=2, ensure_ascii=False, default=str)

    print("\n" + "=" * 78)
    print("A/B/C EXPERIMENT RESULTS")
    print("=" * 78)

    for result in results:
        metrics = result.get("metrics", {})
        print(f"\n{result['variant']}")
        print("  Description chars:", result["description_characters"])
        print("  Gemini requests:", metrics.get("gemini_api_requests", "not captured"))
        print("  Input tokens:", metrics.get("input_tokens", "not captured"))
        print("  Output tokens:", metrics.get("output_tokens", "not captured"))
        print("  MCP executions:", metrics.get("mcp_executions", "not captured"))
        print("  Elapsed seconds:", metrics.get("elapsed_seconds", result["elapsed_seconds_wall_clock"]))
        print("  Schema tools selected:", result["schema_tools_selected"])
        print("  Error:", result["error"])
        print("  Answer:", (result["answer"] or "")[:1200])

    print("\nDetailed report saved to:", report_path.resolve())
    print("Compare both token efficiency and answer/tool correctness.")
    print("Do not select a winner based on token reduction alone.")


if __name__ == "__main__":
    asyncio.run(main())
