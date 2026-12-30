
import logging
import os
import time
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from google import genai
from google.genai import types


logger = logging.getLogger(__name__)


# Load environment variables from the project root .env file.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = PROJECT_ROOT / ".env"

load_dotenv(ENV_PATH)

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_MODEL = os.getenv("GEMINI_MODEL")

if not GEMINI_API_KEY:
    raise RuntimeError("GEMINI_API_KEY is missing from .env")

if not GEMINI_MODEL:
    raise RuntimeError("GEMINI_MODEL is missing from .env")


class GeminiClient:
    """
    Handles communication with Gemini.

    Responsibilities:
    1. Initialize the Gemini SDK client.
    2. Convert adapter declarations into Gemini SDK objects.
    3. Send conversation contents and tool declarations to Gemini.
    4. Return the raw Gemini response to the agent service.

    This class does not execute MCP tools.
    """

    def __init__(self):
        self.model = GEMINI_MODEL

        # Counts actual calls attempted by this client instance.
        # Failed HTTP/API calls are counted as attempts too.
        self.metrics = {
            "attempts": 0,
            "successes": 0,
            "failures": 0,
            "total_duration_seconds": 0.0,
            "last_status_code": None,
            "last_error": None,
        }

        self.client = genai.Client(
            api_key=GEMINI_API_KEY
        )

        print(f"Gemini client initialized. Model: {self.model}")

    @staticmethod
    def build_gemini_tool(declarations: list[Any]) -> types.Tool:
        """
        Convert our adapter declarations into a Gemini Tool.

        The adapter may provide dictionaries or already-created
        FunctionDeclaration objects.
        """

        function_declarations = []

        for declaration in declarations:

            if isinstance(declaration, types.FunctionDeclaration):
                function_declarations.append(declaration)
                continue

            if not isinstance(declaration, dict):
                raise TypeError(
                    "Each Gemini declaration must be a dictionary "
                    "or FunctionDeclaration object."
                )

            declaration_data = dict(declaration)

            # Support either schema property name.
            if (
                "parameters" in declaration_data
                and "parameters_json_schema" not in declaration_data
            ):
                declaration_data["parameters_json_schema"] = (
                    declaration_data.pop("parameters")
                )

            function_declarations.append(
                types.FunctionDeclaration(**declaration_data)
            )

        return types.Tool(
            function_declarations=function_declarations
        )

    async def generate(
        self,
        contents: list,
        declarations: list[Any],
        system_instruction: str | None = None
    ):
        """
        Send conversation history and available tools to Gemini.

        Automatic function execution is disabled because our
        agent_service will execute MCP tools manually.
        """

        gemini_tool = self.build_gemini_tool(declarations)

        config = types.GenerateContentConfig(
            tools=[gemini_tool],
            automatic_function_calling=(
                types.AutomaticFunctionCallingConfig(
                    disable=True
                )
            ),
            system_instruction=system_instruction,
            temperature=0.1,
        )

        # Increment before sending so failed requests are not omitted
        # from the API-attempt count.
        self.metrics["attempts"] += 1
        attempt_number = self.metrics["attempts"]
        request_start = time.perf_counter()

        logger.info(
            "GEMINI API ATTEMPT | Attempt=%s | Model=%s",
            attempt_number,
            self.model,
        )

        try:
            response = await self.client.aio.models.generate_content(
                model=self.model,
                contents=contents,
                config=config,
            )

        except Exception as exc:
            duration = time.perf_counter() - request_start
            status_code = (
                getattr(exc, "code", None)
                or getattr(exc, "status_code", None)
            )

            response_obj = getattr(exc, "response", None)
            if status_code is None and response_obj is not None:
                status_code = getattr(response_obj, "status_code", None)

            self.metrics["failures"] += 1
            self.metrics["total_duration_seconds"] += duration
            self.metrics["last_status_code"] = status_code
            self.metrics["last_error"] = str(exc)[:1000]

            logger.exception(
                "GEMINI API FAILURE | Attempt=%s | Duration=%.2fs | "
                "Status=%s | Error=%s",
                attempt_number,
                duration,
                status_code,
                str(exc)[:1000],
            )
            raise

        duration = time.perf_counter() - request_start
        self.metrics["successes"] += 1
        self.metrics["total_duration_seconds"] += duration
        self.metrics["last_status_code"] = 200
        self.metrics["last_error"] = None

        logger.info(
            "GEMINI API SUCCESS | Attempt=%s | Duration=%.2fs",
            attempt_number,
            duration,
        )

        return response

    def get_metrics(self) -> dict:
        """Return a snapshot of Gemini API request metrics."""
        return dict(self.metrics)

    async def close(self):
        """Close the asynchronous Gemini client."""
        await self.client.aio.aclose()
