"""Profile PostHog MCP schemas without making any Gemini API requests.

Run from the project root:
    python -m scripts.profile_schema_sizes

Purpose:
    - Load the existing cached/discovered MCP registry.
    - Measure raw MCP input schemas and converted Gemini declarations.
    - Identify large descriptions, nested properties, enums, and arrays.
    - Write a JSON report to logs/schema_size_report.json.

This script does not modify the registry, adapter, broker, or agent service.
"""

import asyncio
import json
from pathlib import Path
from typing import Any

from services.tool_registry_cache import get_tool_registry
from services.tool_adapter import build_gemini_tool_declarations

PROJECT_ROOT = Path(__file__).resolve().parents[1]
LOG_DIR = PROJECT_ROOT / "logs"
REPORT_PATH = LOG_DIR / "schema_size_report.json"


def compact_json_size(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str))


def walk_schema(value: Any, depth: int = 0) -> dict[str, int]:
    """Count schema structures and description characters recursively."""
    stats = {
        "properties": 0,
        "description_count": 0,
        "description_characters": 0,
        "enum_values": 0,
        "array_nodes": 0,
        "object_nodes": 0,
        "max_depth": depth,
    }

    if isinstance(value, dict):
        if isinstance(value.get("description"), str):
            stats["description_count"] += 1
            stats["description_characters"] += len(value["description"])
        if isinstance(value.get("properties"), dict):
            stats["properties"] += len(value["properties"])
            stats["object_nodes"] += 1
        if value.get("type") == "array":
            stats["array_nodes"] += 1
        if isinstance(value.get("enum"), list):
            stats["enum_values"] += len(value["enum"])

        for child in value.values():
            child_stats = walk_schema(child, depth + 1)
            for key in stats:
                if key == "max_depth":
                    stats[key] = max(stats[key], child_stats[key])
                else:
                    stats[key] += child_stats[key]

    elif isinstance(value, list):
        for child in value:
            child_stats = walk_schema(child, depth + 1)
            for key in stats:
                if key == "max_depth":
                    stats[key] = max(stats[key], child_stats[key])
                else:
                    stats[key] += child_stats[key]

    return stats


async def main() -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    print("\nPOSTHOG MCP SCHEMA SIZE PROFILE")
    print("=" * 72)
    print("Loading MCP registry. No Gemini API calls will be made.")

    registry = await get_tool_registry()
    adapter_result = build_gemini_tool_declarations(registry)

    declarations_by_name = {
        item.get("name"): item
        for item in adapter_result["declarations"]
    }
    mcp_to_gemini = {
        mcp_name: gemini_name
        for gemini_name, mcp_name in adapter_result["name_map"].items()
    }

    rows = []
    for mcp_name, tool_info in registry.items():
        raw_schema = tool_info.get("input_schema") or {}
        gemini_name = mcp_to_gemini.get(mcp_name)
        declaration = declarations_by_name.get(gemini_name) if gemini_name else None
        converted_parameters = declaration.get("parameters", {}) if declaration else {}
        description = tool_info.get("description", "") or ""
        raw_stats = walk_schema(raw_schema)

        rows.append({
            "mcp_tool": mcp_name,
            "gemini_function": gemini_name,
            "raw_schema_characters": compact_json_size(raw_schema),
            "tool_description_characters": len(description),
            "converted_declaration_characters": compact_json_size(declaration) if declaration else None,
            "converted_parameter_characters": compact_json_size(converted_parameters) if declaration else None,
            "raw_schema_stats": raw_stats,
            "conversion_error": next((e["error"] for e in adapter_result["errors"] if e["tool"] == mcp_name), None),
        })

    rows.sort(key=lambda row: row["converted_declaration_characters"] or row["raw_schema_characters"], reverse=True)

    report = {
        "tool_count": len(registry),
        "converted_declaration_count": len(adapter_result["declarations"]),
        "conversion_error_count": len(adapter_result["errors"]),
        "total_raw_schema_characters": sum(row["raw_schema_characters"] for row in rows),
        "total_converted_declaration_characters": sum(row["converted_declaration_characters"] or 0 for row in rows),
        "largest_tools": rows,
        "conversion_errors": adapter_result["errors"],
    }

    REPORT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"Discovered tools: {report['tool_count']}")
    print(f"Converted declarations: {report['converted_declaration_count']}")
    print(f"Conversion errors: {report['conversion_error_count']}")
    print(f"Total raw schema characters: {report['total_raw_schema_characters']:,}")
    print(f"Total converted declaration characters: {report['total_converted_declaration_characters']:,}")
    print("\nLargest schemas (top 15):")
    print("-" * 72)
    for row in rows[:15]:
        converted = row["converted_declaration_characters"]
        converted_text = f"{converted:,}" if converted is not None else "FAILED"
        stats = row["raw_schema_stats"]
        print(
            f"{row['mcp_tool']:<30} "
            f"raw={row['raw_schema_characters']:>8,}  "
            f"declaration={converted_text:>8}  "
            f"desc_chars={stats['description_characters']:>7,}  "
            f"properties={stats['properties']:>4}  "
            f"enums={stats['enum_values']:>4}  "
            f"depth={stats['max_depth']:>2}"
        )

    print(f"\nJSON report: {REPORT_PATH}")
    print("Completed. No Gemini API requests were made.")


if __name__ == "__main__":
    asyncio.run(main())
