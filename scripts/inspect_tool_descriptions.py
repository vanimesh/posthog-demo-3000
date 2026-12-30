
"""Inspect PostHog MCP tool descriptions for oversized or repeated content.

Run from the project root:
    python -m scripts.inspect_tool_descriptions

No Gemini API calls are made. No PostHog analytics queries are executed.
Existing project files are not modified.
"""

import asyncio
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from services.tool_registry_cache import get_tool_registry

PROJECT_ROOT = Path(__file__).resolve().parents[1]
LOG_DIR = PROJECT_ROOT / "logs"
REPORT_PATH = LOG_DIR / "tool_description_report.json"

TOP_N = 15


def normalize_paragraph(text: str) -> str:
    """Normalize whitespace for duplicate-content detection."""
    return re.sub(r"\s+", " ", text).strip().lower()


def split_paragraphs(description: str) -> list[str]:
    """Split a description into non-empty paragraphs."""
    return [
        part.strip()
        for part in re.split(r"\n\s*\n", description)
        if part.strip()
    ]


def inspect_description(description: str) -> dict[str, Any]:
    paragraphs = split_paragraphs(description)

    normalized = [
        normalize_paragraph(p)
        for p in paragraphs
    ]

    counts = Counter(normalized)

    duplicates = [
        {
            "text": paragraph,
            "occurrences": count,
            "characters": len(paragraph),
        }
        for paragraph, count in counts.items()
        if count > 1
    ]

    headings = []
    for line in description.splitlines():
        candidate = line.strip()
        if not candidate:
            continue

        if (
            candidate.startswith("#")
            or (candidate.endswith(":") and len(candidate) < 150)
        ):
            headings.append(candidate)

    return {
        "character_count": len(description),
        "word_count": len(description.split()),
        "line_count": len(description.splitlines()),
        "paragraph_count": len(paragraphs),
        "duplicate_paragraph_count": len(duplicates),
        "duplicate_paragraphs": duplicates,
        "headings": headings,
        "first_2000_characters": description[:2000],
        "last_2000_characters": description[-2000:],
        "full_description": description,
    }


async def main() -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    print("\nPOSTHOG MCP TOOL DESCRIPTION INSPECTOR")
    print("=" * 72)
    print("Loading MCP registry...")
    print("No Gemini API calls will be made.")

    registry = await get_tool_registry()

    rows = []

    for tool_name, tool_info in registry.items():
        description = tool_info.get("description") or ""
        details = inspect_description(description)

        rows.append({
            "mcp_tool": tool_name,
            **details,
        })

    rows.sort(
        key=lambda row: row["character_count"],
        reverse=True,
    )

    report = {
        "tool_count": len(registry),
        "tools_with_descriptions": sum(
            1 for row in rows if row["character_count"] > 0
        ),
        "total_description_characters": sum(
            row["character_count"] for row in rows
        ),
        "largest_descriptions": rows[:TOP_N],
        "all_tool_descriptions": rows,
    }

    REPORT_PATH.write_text(
        json.dumps(report, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    print(f"\nDiscovered tools: {report['tool_count']}")
    print(
        "Total description characters: "
        f"{report['total_description_characters']:,}"
    )

    print(f"\nLargest {TOP_N} tool descriptions:")
    print("-" * 72)

    for row in rows[:TOP_N]:
        print(
            f"{row['mcp_tool']:<30} "
            f"characters={row['character_count']:>8,}  "
            f"words={row['word_count']:>7,}  "
            f"paragraphs={row['paragraph_count']:>4}  "
            f"duplicates={row['duplicate_paragraph_count']:>3}"
        )

    print("\nDetailed report:")
    print(REPORT_PATH)
    print("\nCompleted. No Gemini API requests were made.")


if __name__ == "__main__":
    asyncio.run(main())
