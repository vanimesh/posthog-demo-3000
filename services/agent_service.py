
import json
from google.genai import types

from services.mcp_client import posthog_mcp_connection
from services.tool_registry import discover_tool_registry
from services.tool_adapter import build_gemini_tool_declarations
from services.mcp_executor import execute_mcp_tool
from services.gemini_client import GeminiClient

from services.tool_adapter import build_gemini_tool_declarations
SYSTEM_INSTRUCTION = """
You are a PostHog analytics assistant.

You have access to PostHog analytics tools.

Instructions:
1. Use PostHog tools whenever the user asks for actual project analytics.
2. Select the most appropriate tool based on the question.
3. Never invent analytics data or tool results.
4. Base your answers on actual tool execution results.
5. If a tool returns an error, explain the issue clearly.
6. If the available data is insufficient, say so.
7. Present results clearly and concisely.
8. Do not claim that a tool was executed unless it was actually executed.
"""


MAX_TOOL_ROUNDS = 5


def extract_function_calls(response):
    """
    Extract all function calls from Gemini's response.
    """

    function_calls = []

    if not response.candidates:
        return function_calls

    candidate = response.candidates[0]

    if not candidate.content or not candidate.content.parts:
        return function_calls

    for part in candidate.content.parts:

        if part.function_call:
            function_calls.append(part.function_call)

    return function_calls


def extract_text_response(response):
    """
    Extract normal text from Gemini's response.
    """

    if not response.candidates:
        return ""

    candidate = response.candidates[0]

    if not candidate.content or not candidate.content.parts:
        return ""

    text_parts = []

    for part in candidate.content.parts:

        if part.text:
            text_parts.append(part.text)

    return "\n".join(text_parts).strip()


async def ask_posthog(question: str) -> str:
    """
    Main agent entry point.

    Gemini selects tools dynamically.
    MCP executor executes them generically.
    Gemini produces the final response.
    """

    if not isinstance(question, str) or not question.strip():
        raise ValueError("Question cannot be empty.")

    gemini = GeminiClient()

    try:

        async with posthog_mcp_connection() as mcp_client:

            # ------------------------------------------------
            # 1. Discover MCP tools dynamically
            # ------------------------------------------------

            registry = await discover_tool_registry(mcp_client)

            print(f"Discovered MCP tools: {len(registry)}")

            # ------------------------------------------------
            # 2. Convert MCP schemas into Gemini declarations
            # ------------------------------------------------

            adapter_result = build_gemini_tool_declarations(
    registry
)

            declarations = adapter_result["declarations"]
            name_map = adapter_result["name_map"]
            errors = adapter_result["errors"]

            if errors:
                raise RuntimeError(
                    f"Schema conversion errors: {errors}"
                )

            print(
                f"Gemini declarations available: {len(declarations)}"
            )

            # ------------------------------------------------
            # 3. Prepare conversation
            # ------------------------------------------------

            contents = [
                types.Content(
                    role="user",
                    parts=[
                        types.Part.from_text(text=question)
                    ]
                )
            ]

            # ------------------------------------------------
            # 4. Gemini tool-selection loop
            # ------------------------------------------------

            for round_number in range(1, MAX_TOOL_ROUNDS + 1):

                print(
                    f"\nGemini interaction round: {round_number}"
                )

                response = await gemini.generate(
                    contents=contents,
                    declarations=declarations,
                    system_instruction=SYSTEM_INSTRUCTION
                )

                function_calls = extract_function_calls(
                    response
                )

                # No function call means Gemini has produced
                # its final natural-language response.

                if not function_calls:

                    final_answer = extract_text_response(
                        response
                    )

                    if not final_answer:
                        raise RuntimeError(
                            "Gemini returned no text or function call."
                        )

                    print("\nGemini final answer generated.")

                    return final_answer

                # Preserve Gemini's original function-call response.
                contents.append(
                    response.candidates[0].content
                )

                # ------------------------------------------------
                # 5. Execute selected MCP tools
                # ------------------------------------------------

                for function_call in function_calls:

                    function_name = function_call.name

                    arguments = dict(function_call.args or {})

                    print(
                        f"Gemini selected function: {function_name}"
                    )

                    print(
                        "Arguments:",
                        json.dumps(arguments, default=str)
                    )

                    try:

                        execution_result = await execute_mcp_tool(
                            mcp_client=mcp_client,
                            gemini_function_name=function_name,
                            arguments=arguments,
                            name_map=name_map
                        )

                    except Exception as exc:

                        execution_result = {
                            "success": False,
                            "error": str(exc)
                        }

                    # ------------------------------------------------
                    # 6. Return tool result to Gemini
                    # ------------------------------------------------

                    contents.append(
                        types.Content(
                            role="user",
                            parts=[
                                types.Part.from_function_response(
                                    name=function_name,
                                    response={
                                        "result": execution_result
                                    }
                                )
                            ]
                        )
                    )

            raise RuntimeError(
                f"Maximum tool-call rounds ({MAX_TOOL_ROUNDS}) reached."
            )

    finally:

        await gemini.close()
