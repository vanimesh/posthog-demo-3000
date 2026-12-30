
import hashlib
import json
import logging
import time
import uuid

from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from google.genai import types

from services.tool_registry_cache import get_tool_registry
from services.tool_catalogue import (
    build_tool_catalogue,
    render_tool_catalogue,
)
from services.schema_broker import get_gemini_schemas_for_tools
from services.mcp_client import posthog_mcp_connection
from services.mcp_executor import execute_mcp_tool
from services.gemini_client import GeminiClient
from services.context_manager import RollingContextManager


# ============================================================
# CONFIGURATION
# ============================================================

PROJECT_ROOT = Path(__file__).resolve().parents[1]

LOG_DIR = PROJECT_ROOT / "logs"
LOG_FILE = LOG_DIR / "progressive_agent.log"

LOG_DIR.mkdir(parents=True, exist_ok=True)

MAX_GEMINI_ROUNDS = 12
MAX_SCHEMA_REQUESTS = 10
MAX_MCP_EXECUTIONS = 15

MAX_LOG_CHARS = 30000
MAX_TOOL_RESULT_CHARS = 12000
MAX_SUMMARY_CHARS = 3000
MAX_ARCHIVE_CHARS = 12000


# ============================================================
# LOGGER SETUP
# ============================================================

logger = logging.getLogger("progressive_agent")

logger.setLevel(logging.INFO)
logger.propagate = False

if not logger.handlers:

    file_handler = RotatingFileHandler(
        LOG_FILE,
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler.setFormatter(formatter)

    logger.addHandler(file_handler)


def log_json(label: str, value: Any) -> None:
    """Write JSON diagnostic information to the logfile."""

    try:

        serialized = json.dumps(
            value,
            indent=2,
            ensure_ascii=False,
            default=str,
        )

    except Exception:

        serialized = str(value)

    if len(serialized) > MAX_LOG_CHARS:

        serialized = (
            serialized[:MAX_LOG_CHARS]
            + "\n... LOG OUTPUT TRUNCATED ..."
        )

    logger.info("%s:\n%s", label, serialized)


# ============================================================
# GEMINI SYSTEM INSTRUCTION
# ============================================================

SYSTEM_INSTRUCTION = """
You are a PostHog analytics assistant.

You have access to dynamically discoverable PostHog capabilities.

Instructions:

1. Use PostHog tools whenever the user asks for actual analytics.
2. Inspect the capability catalogue before selecting tools.
3. Request detailed schemas using get_tool_schema when needed.
4. Select tools based on their descriptions and schemas.
5. Request only the schemas needed for the question.
6. You may request additional schemas as analysis progresses.
7. You may execute multiple independent or dependent operations.
8. Do not repeat an identical tool call unless necessary.
9. Never invent analytics data or tool results.
10. Base answers on actual tool execution results.
11. Explain tool errors clearly.
12. If data is insufficient, say so.
13. Do not claim execution unless it actually occurred.
14. Present results clearly and concisely.

15. For straightforward analytics questions, prefer the
    most relevant primary capability rather than requesting
    several alternative schemas in advance.

16. Request additional schemas only when another capability
    is needed or the current capability is insufficient.

17. Avoid unnecessarily large data requests. Prefer focused
    queries that answer the user's question.

18. If a tool response is marked as truncated, do not assume
    omitted records or values. Request a narrower result.

19. Previously completed tool interactions may be provided
    as summaries. Use them as historical context.

20. The latest function-call and function-response exchange
    is preserved in its original format.

21. Do not claim that an archived summary contains information
    that was not included in that summary.
"""


# ============================================================
# LOCAL GEMINI FUNCTION DECLARATION
# ============================================================

SCHEMA_REQUEST_DECLARATION = {
    "name": "get_tool_schema",
    "description": (
        "Request detailed input schemas for one or more available "
        "PostHog tools. Use tool names from the capability catalogue."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "tool_names": {
                "type": "array",
                "items": {
                    "type": "string"
                },
                "description": (
                    "Names of PostHog tools whose schemas are needed."
                ),
            }
        },
        "required": ["tool_names"],
    },
}


# ============================================================
# GEMINI RESPONSE HELPERS
# ============================================================

def extract_function_calls(response: Any) -> list[Any]:

    calls = []

    candidates = getattr(response, "candidates", None) or []

    if not candidates:
        return calls

    content = getattr(candidates[0], "content", None)

    if content is None:
        return calls

    for part in getattr(content, "parts", None) or []:

        function_call = getattr(part, "function_call", None)

        if function_call is not None:
            calls.append(function_call)

    return calls


def extract_text_response(response: Any) -> str:

    candidates = getattr(response, "candidates", None) or []

    if not candidates:
        return ""

    content = getattr(candidates[0], "content", None)

    if content is None:
        return ""

    text_parts = []

    for part in getattr(content, "parts", None) or []:

        part_text = getattr(part, "text", None)

        if part_text:
            text_parts.append(part_text)

    return "\n".join(text_parts).strip()


def get_usage_metrics(response: Any) -> dict:

    usage = getattr(response, "usage_metadata", None)

    return {
        "prompt_tokens": (
            getattr(usage, "prompt_token_count", 0) or 0
        ),
        "output_tokens": (
            getattr(usage, "candidates_token_count", 0) or 0
        ),
        "total_tokens": (
            getattr(usage, "total_token_count", 0) or 0
        ),
    }


def normalize_arguments(arguments: Any) -> dict:

    if arguments is None:
        return {}

    if isinstance(arguments, dict):
        return arguments

    try:

        return dict(arguments)

    except (TypeError, ValueError) as exc:

        raise TypeError(
            "Gemini function arguments must be a dictionary."
        ) from exc


# ============================================================
# DECLARATION MANAGEMENT
# ============================================================

def add_declarations(
    existing: dict[str, dict],
    new_declarations: list[dict],
) -> None:
    """Add or replace Gemini function declarations by function name."""

    for declaration in new_declarations:
        function_name = declaration["name"]
        existing[function_name] = declaration


def get_declaration_metrics(declarations: list[dict]) -> dict:
    """Measure the declarations attached to the current Gemini request.

    Character count is a lightweight size indicator, not a token count.
    """
    serialized = json.dumps(
        declarations,
        ensure_ascii=False,
        separators=(",", ":"),
        default=str,
    )

    tool_names = [
        declaration.get("name", "<unnamed>")
        for declaration in declarations
    ]

    schema_declaration_count = sum(
        1
        for name in tool_names
        if name != "get_tool_schema"
    )

    per_declaration = []

    for declaration in declarations:
        declaration_serialized = json.dumps(
            declaration,
            ensure_ascii=False,
            separators=(",", ":"),
            default=str,
        )

        per_declaration.append({
            "name": declaration.get("name", "<unnamed>"),
            "characters": len(declaration_serialized),
        })

    return {
        "declaration_count": len(declarations),
        "schema_declaration_count": schema_declaration_count,
        "declaration_characters": len(serialized),
        "tool_names": tool_names,
        "per_declaration": per_declaration,
    }


# ============================================================
# DUPLICATE CALL DETECTION
# ============================================================

def normalize_for_fingerprint(value: Any) -> Any:

    ignored_keys = {
        "conversation_id",
        "context",
    }

    if isinstance(value, dict):

        return {
            key: normalize_for_fingerprint(item)
            for key, item in value.items()
            if key not in ignored_keys
        }

    if isinstance(value, list):

        return [
            normalize_for_fingerprint(item)
            for item in value
        ]

    return value


def get_call_fingerprint(
    function_name: str,
    arguments: dict,
) -> str:

    normalized_arguments = normalize_for_fingerprint(
        arguments
    )

    normalized = json.dumps(
        {
            "function": function_name,
            "arguments": normalized_arguments,
        },
        sort_keys=True,
        default=str,
    )

    return hashlib.sha256(
        normalized.encode("utf-8")
    ).hexdigest()


# ============================================================
# TOOL RESULT COMPACTION
# ============================================================

def compact_tool_result(
    result: dict,
    max_chars: int = MAX_TOOL_RESULT_CHARS,
) -> dict:

    serialized = json.dumps(
        result,
        ensure_ascii=False,
        default=str,
    )

    if len(serialized) <= max_chars:
        return result

    half = max_chars // 2

    compacted = (
        serialized[:half]
        + "\n... RESULT TRUNCATED BY AGENT ...\n"
        + serialized[-half:]
    )

    return {
        "success": result.get("success", False),
        "truncated": True,
        "original_characters": len(serialized),
        "message": (
            "The tool response was too large. "
            "Only the beginning and end are included. "
            "Request a narrower result if more detail is required."
        ),
        "partial_result": compacted,
    }


# ============================================================
# INTERACTION SUMMARY
# ============================================================

def build_interaction_summary(
    function_name: str,
    arguments: dict,
    result: dict,
) -> str:
    """
    Create a bounded summary of a completed tool interaction.

    Retains actual returned information where possible.
    """

    summary = {
        "tool": function_name,
        "arguments": arguments,
        "result": result,
    }

    serialized = json.dumps(
        summary,
        ensure_ascii=False,
        default=str,
    )

    if len(serialized) > MAX_SUMMARY_CHARS:

        serialized = (
            serialized[:MAX_SUMMARY_CHARS]
            + "\n... SUMMARY TRUNCATED ..."
        )

    return serialized


# ============================================================
# MAIN PROGRESSIVE AGENT
# ============================================================

async def ask_posthog_progressive(question: str) -> str:

    if not isinstance(question, str) or not question.strip():

        raise ValueError(
            "Question must be a non-empty string."
        )

    request_id = str(uuid.uuid4())[:8]

    gemini = GeminiClient()

    total_prompt_tokens = 0
    total_output_tokens = 0
    total_reported_tokens = 0

    total_api_requests = 0
    schema_request_count = 0
    mcp_execution_count = 0

    call_result_cache = {}

    start_time = time.perf_counter()

    answer = None

    logger.info("=" * 65)

    logger.info(
        "NEW PROGRESSIVE AGENT REQUEST | ID=%s",
        request_id,
    )

    logger.info("User question: %s", question)

    print(f"\n[Agent] Request ID: {request_id}")
    print(f"[Agent] Diagnostic log: {LOG_FILE}")

    try:

        # ----------------------------------------------------
        # STEP 1: GET CACHED REGISTRY
        # ----------------------------------------------------

        registry = await get_tool_registry()

        logger.info(
            "Registry loaded. Tool count=%s",
            len(registry),
        )

        print(
            f"\n[Agent] Registry contains {len(registry)} tools."
        )

        # ----------------------------------------------------
        # STEP 2: BUILD COMPACT CATALOGUE
        # ----------------------------------------------------

        catalogue = build_tool_catalogue(registry)

        catalogue_text = render_tool_catalogue(catalogue)

        logger.info(
            "Compact catalogue created. Entries=%s",
            len(catalogue),
        )

        log_json(
            "Tool catalogue",
            catalogue,
        )

        print(
            f"[Agent] Compact catalogue contains "
            f"{len(catalogue)} capabilities."
        )

        # ----------------------------------------------------
        # STEP 3: INITIAL GEMINI DECLARATION
        # ----------------------------------------------------

        active_declarations = {
            "get_tool_schema": SCHEMA_REQUEST_DECLARATION
        }

        name_map = {}

        initial_contents = [
            types.Content(
                role="user",
                parts=[
                    types.Part.from_text(
                        text=(
                            f"{catalogue_text}\n\n"
                            f"User question:\n{question}"
                        )
                    )
                ],
            )
        ]

        # Initialize rolling context.
        context_manager = RollingContextManager(
            initial_contents=initial_contents,
            max_archive_chars=MAX_ARCHIVE_CHARS,
        )

        # ----------------------------------------------------
        # STEP 4: CONNECT TO MCP
        # ----------------------------------------------------

        async with posthog_mcp_connection() as mcp_client:

            # ------------------------------------------------
            # STEP 5: GEMINI ORCHESTRATION LOOP
            # ------------------------------------------------

            for round_number in range(
                1,
                MAX_GEMINI_ROUNDS + 1,
            ):

                print(
                    f"\n[Agent] Gemini round {round_number}"
                )

                logger.info(
                    "GEMINI ROUND START | Round=%s",
                    round_number,
                )

                # Build bounded conversation history.
                contents = context_manager.build_contents()

                context_characters = sum(
                    len(
                        getattr(part, "text", "") or ""
                    )
                    for content in contents
                    for part in (
                        getattr(content, "parts", None) or []
                    )
                )

                logger.info(
                    "CONTEXT METRICS | Round=%s | "
                    "Messages=%s | Archive summaries=%s | "
                    "Archive characters=%s | "
                    "Approx text characters=%s",
                    round_number,
                    len(contents),
                    context_manager.get_archive_count(),
                    context_manager.get_archive_characters(),
                    context_characters,
                )

                declarations = list(
                    active_declarations.values()
                )

                declaration_metrics = get_declaration_metrics(
                    declarations
                )

                logger.info(
                    "GEMINI DECLARATION METRICS | "
                    "Round=%s | Total=%s | Schema declarations=%s | "
                    "Characters=%s | Tools=%s",
                    round_number,
                    declaration_metrics["declaration_count"],
                    declaration_metrics["schema_declaration_count"],
                    declaration_metrics["declaration_characters"],
                    declaration_metrics["tool_names"],
                )

                print(
                    "[Declaration Metrics] "
                    f"Total: {declaration_metrics['declaration_count']}, "
                    f"Schema tools: "
                    f"{declaration_metrics['schema_declaration_count']}, "
                    f"Characters: "
                    f"{declaration_metrics['declaration_characters']}"
                )

                print("[Declaration Size Breakdown]")
                for item in declaration_metrics["per_declaration"]:
                    print(
                        f"  {item['name']}: "
                        f"{item['characters']} characters"
                    )

                logger.info(
                    "GEMINI DECLARATION SIZE BREAKDOWN | Round=%s | %s",
                    round_number,
                    declaration_metrics["per_declaration"],
                )

                gemini_start = time.perf_counter()

                try:

                    response = await gemini.generate(
                        contents=contents,
                        declarations=declarations,
                        system_instruction=SYSTEM_INSTRUCTION,
                    )

                except Exception:

                    logger.exception(
                        "GEMINI API ERROR | Round=%s",
                        round_number,
                    )

                    raise

                gemini_duration = (
                    time.perf_counter() - gemini_start
                )

                total_api_requests += 1

                usage = get_usage_metrics(response)

                total_prompt_tokens += usage["prompt_tokens"]
                total_output_tokens += usage["output_tokens"]
                total_reported_tokens += usage["total_tokens"]

                logger.info(
                    "GEMINI ROUND METRICS | Round=%s | "
                    "Duration=%.2fs | Input=%s | Output=%s | "
                    "Reported total=%s",
                    round_number,
                    gemini_duration,
                    usage["prompt_tokens"],
                    usage["output_tokens"],
                    usage["total_tokens"],
                )

                print(
                    "[Gemini Usage] "
                    f"Input: {usage['prompt_tokens']}, "
                    f"Output: {usage['output_tokens']}, "
                    f"Total: {usage['total_tokens']}"
                )

                function_calls = extract_function_calls(response)

                # --------------------------------------------
                # GEMINI HAS FINISHED
                # --------------------------------------------

                if not function_calls:

                    answer = extract_text_response(response)

                    logger.info(
                        "GEMINI FINAL ANSWER RECEIVED"
                    )

                    log_json(
                        "Final answer",
                        answer,
                    )

                    if not answer:

                        answer = (
                            "Gemini returned neither a final "
                            "answer nor a function call."
                        )

                    break

                # Preserve Gemini's native function-call content.
                model_content = response.candidates[0].content

                function_responses = []
                interaction_summaries = []

                # --------------------------------------------
                # PROCESS FUNCTION CALLS
                # --------------------------------------------

                for function_call in function_calls:

                    function_name = function_call.name

                    arguments = normalize_arguments(
                        getattr(function_call, "args", None)
                    )

                    print(
                        f"[Agent] Requested function: "
                        f"{function_name}"
                    )

                    logger.info(
                        "FUNCTION REQUEST | Round=%s | Name=%s",
                        round_number,
                        function_name,
                    )

                    log_json(
                        f"Function arguments: {function_name}",
                        arguments,
                    )

                    # ----------------------------------------
                    # A. LOCAL SCHEMA BROKER
                    # ----------------------------------------

                    if function_name == "get_tool_schema":

                        if (
                            schema_request_count
                            >= MAX_SCHEMA_REQUESTS
                        ):

                            result = {
                                "success": False,
                                "error": (
                                    "Schema request limit reached."
                                ),
                            }

                        else:

                            requested_names = arguments.get(
                                "tool_names"
                            )

                            if not isinstance(
                                requested_names,
                                list,
                            ):

                                result = {
                                    "success": False,
                                    "error": (
                                        "tool_names must be a list."
                                    ),
                                }

                            else:

                                broker_start = time.perf_counter()

                                broker_result = (
                                    get_gemini_schemas_for_tools(
                                        registry,
                                        requested_names,
                                    )
                                )

                                broker_duration = (
                                    time.perf_counter()
                                    - broker_start
                                )

                                schema_request_count += 1

                                add_declarations(
                                    active_declarations,
                                    broker_result["declarations"],
                                )

                                name_map.update(
                                    broker_result["name_map"]
                                )

                                result = {
                                    "success": (
                                        len(
                                            broker_result["errors"]
                                        ) == 0
                                    ),
                                    "requested_tools": (
                                        broker_result[
                                            "requested_tools"
                                        ]
                                    ),
                                    "selected_tools": (
                                        broker_result[
                                            "selected_tools"
                                        ]
                                    ),
                                    "unknown_tools": (
                                        broker_result[
                                            "unknown_tools"
                                        ]
                                    ),
                                    "schema_count": (
                                        broker_result[
                                            "schema_count"
                                        ]
                                    ),
                                    "errors": (
                                        broker_result["errors"]
                                    ),
                                    "message": (
                                        "Requested schemas are "
                                        "available to Gemini."
                                    ),
                                }

                                logger.info(
                                    "SCHEMA BROKER | Duration=%.4fs | "
                                    "Selected=%s | Total declarations=%s",
                                    broker_duration,
                                    broker_result["selected_tools"],
                                    len(active_declarations),
                                )

                                log_json(
                                    "Schema broker result",
                                    result,
                                )

                                print(
                                    "[Schema Broker] Retrieved schemas: "
                                    f"{broker_result['selected_tools']}"
                                )

                    # ----------------------------------------
                    # B. ACTUAL POSTHOG MCP EXECUTION
                    # ----------------------------------------

                    else:

                        fingerprint = get_call_fingerprint(
                            function_name,
                            arguments,
                        )

                        cached_call = call_result_cache.get(fingerprint)
                        duplicate = cached_call is not None

                        if duplicate:
                            previous_round = cached_call["round"]
                            result = cached_call["result"]

                            logger.warning(
                                "DUPLICATE CALL CACHE HIT | "
                                "Function=%s | Current round=%s | "
                                "First round=%s",
                                function_name,
                                round_number,
                                previous_round,
                            )

                            print(
                                "[Agent] Duplicate call detected. "
                                "Reusing previously successful result."
                            )

                        elif (
                            mcp_execution_count
                            >= MAX_MCP_EXECUTIONS
                        ):
                            result = {
                                "success": False,
                                "error": "MCP execution limit reached.",
                            }

                        elif function_name not in name_map:
                            result = {
                                "success": False,
                                "error": (
                                    "Tool schema was not retrieved "
                                    "or function name is unknown."
                                ),
                            }

                        else:
                            print(
                                f"Executing MCP tool: "
                                f"{name_map[function_name]}"
                            )

                            mcp_start = time.perf_counter()

                            try:
                                result = await execute_mcp_tool(
                                    mcp_client=mcp_client,
                                    gemini_function_name=function_name,
                                    arguments=arguments,
                                    name_map=name_map,
                                )

                            except Exception:
                                logger.exception(
                                    "MCP EXECUTION ERROR | "
                                    "Function=%s | Round=%s",
                                    function_name,
                                    round_number,
                                )
                                raise

                            mcp_duration = (
                                time.perf_counter() - mcp_start
                            )

                            mcp_execution_count += 1

                            # Cache only successful MCP results.
                            if (
                                isinstance(result, dict)
                                and result.get("success") is True
                            ):
                                call_result_cache[fingerprint] = {
                                    "round": round_number,
                                    "result": result,
                                }

                            logger.info(
                                "MCP EXECUTION COMPLETE | "
                                "Function=%s | Duration=%.2fs | "
                                "Success=%s | Duplicate=%s",
                                function_name,
                                mcp_duration,
                                result.get("success"),
                                duplicate,
                            )

                            log_json(
                                f"MCP execution arguments: {function_name}",
                                arguments,
                            )

                            log_json(
                                f"MCP execution result: {function_name}",
                                result,
                            )

                    # ----------------------------------------
                    # C. COMPACT RESULT
                    # ----------------------------------------

                    gemini_result = compact_tool_result(result)

                    if gemini_result.get("truncated"):

                        logger.warning(
                            "TOOL RESULT COMPACTED | Function=%s | "
                            "Original characters=%s",
                            function_name,
                            gemini_result.get(
                                "original_characters"
                            ),
                        )

                    # ----------------------------------------
                    # D. CREATE FUNCTION RESPONSE
                    # ----------------------------------------

                    function_responses.append(
                        types.Part.from_function_response(
                            name=function_name,
                            response={
                                "result": gemini_result
                            },
                        )
                    )

                    # ----------------------------------------
                    # E. CREATE ARCHIVE SUMMARY
                    # ----------------------------------------

                    summary = build_interaction_summary(
                        function_name=function_name,
                        arguments=arguments,
                        result=gemini_result,
                    )

                    interaction_summaries.append(summary)

                # --------------------------------------------
                # STEP 6: RECORD LATEST INTERACTION
                # --------------------------------------------

                if function_responses:

                    function_response_content = (
                        types.Content(
                            role="user",
                            parts=function_responses,
                        )
                    )

                    summary_text = (
                        "\n\n".join(interaction_summaries)
                    )

                    context_manager.record_interaction(
                        model_content=model_content,
                        function_response_content=(
                            function_response_content
                        ),
                        summary_text=summary_text,
                    )

                    logger.info(
                        "CONTEXT UPDATED | Archived summaries=%s | "
                        "Archive characters=%s",
                        context_manager.get_archive_count(),
                        context_manager.get_archive_characters(),
                    )

        if answer is None:

            answer = (
                "The agent reached the maximum number of "
                "Gemini rounds without producing a final answer."
            )

        return answer

    except Exception:

        logger.exception(
            "PROGRESSIVE AGENT FAILED | Request ID=%s",
            request_id,
        )

        raise

    finally:

        elapsed = time.perf_counter() - start_time

        summary = {
            "request_id": request_id,
            "gemini_api_requests": total_api_requests,
            "schema_requests": schema_request_count,
            "mcp_executions": mcp_execution_count,
            "input_tokens": total_prompt_tokens,
            "output_tokens": total_output_tokens,
            "reported_total_tokens": total_reported_tokens,
            "last_declaration_count": (
                declaration_metrics["declaration_count"]
                if "declaration_metrics" in locals()
                else 0
            ),
            "last_schema_declaration_count": (
                declaration_metrics["schema_declaration_count"]
                if "declaration_metrics" in locals()
                else 0
            ),
            "last_declaration_characters": (
                declaration_metrics["declaration_characters"]
                if "declaration_metrics" in locals()
                else 0
            ),
            "elapsed_seconds": round(elapsed, 2),
            "completed_with_answer": answer is not None,
        }

        log_json(
            "PROGRESSIVE AGENT SUMMARY",
            summary,
        )

        print("\n" + "=" * 55)
        print("PROGRESSIVE AGENT SUMMARY")
        print("=" * 55)
        print("Request ID:", request_id)
        print("Gemini API requests:", total_api_requests)
        print("Schema requests:", schema_request_count)
        print("MCP executions:", mcp_execution_count)
        print("Total input tokens:", total_prompt_tokens)
        print("Total output tokens:", total_output_tokens)
        print("Reported total tokens:", total_reported_tokens)
        print(
            "Last declaration count:",
            summary["last_declaration_count"],
        )
        print(
            "Last schema declaration count:",
            summary["last_schema_declaration_count"],
        )
        print(
            "Last declaration characters:",
            summary["last_declaration_characters"],
        )
        print(f"Elapsed seconds: {elapsed:.2f}")
        print("Log file:", LOG_FILE)
        print("=" * 55)

        try:

            await gemini.close()

        except Exception:

            logger.exception(
                "Failed to close Gemini client."
            )
