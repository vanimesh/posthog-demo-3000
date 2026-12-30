
import asyncio
from types import SimpleNamespace
from unittest.mock import patch

from services.gemini_client import GeminiClient


class FakeModels:
    def __init__(self, outcomes):
        self.outcomes = iter(outcomes)

    async def generate_content(self, **kwargs):
        outcome = next(self.outcomes)

        if isinstance(outcome, Exception):
            raise outcome

        return outcome


class FakeAsyncClient:
    def __init__(self, outcomes):
        self.models = FakeModels(outcomes)

    async def aclose(self):
        pass


class FakeClient:
    def __init__(self, outcomes):
        self.aio = FakeAsyncClient(outcomes)


async def run_test():
    success_response = SimpleNamespace(
        candidates=[],
        usage_metadata=None,
    )

    simulated_error = RuntimeError("Simulated Gemini failure")
    simulated_error.code = 429

    outcomes = [
        success_response,
        simulated_error,
        success_response,
    ]

    with patch(
        "services.gemini_client.genai.Client",
        side_effect=lambda **kwargs: FakeClient(outcomes),
    ):
        gemini = GeminiClient()

        # Request 1: Success
        await gemini.generate(contents=[], declarations=[])

        metrics = gemini.get_metrics()
        assert metrics["attempts"] == 1
        assert metrics["successes"] == 1
        assert metrics["failures"] == 0

        print("PASS: Successful request counted correctly.")

        # Request 2: Simulated failure
        try:
            await gemini.generate(contents=[], declarations=[])
        except RuntimeError as exc:
            assert str(exc) == "Simulated Gemini failure"
        else:
            raise AssertionError("Expected simulated failure.")

        metrics = gemini.get_metrics()
        assert metrics["attempts"] == 2
        assert metrics["successes"] == 1
        assert metrics["failures"] == 1
        assert metrics["last_status_code"] == 429

        print("PASS: Failed request counted correctly.")
        print("PASS: HTTP status captured.")
        print("PASS: Exception propagated to caller.")

        # Request 3: Success after failure
        await gemini.generate(contents=[], declarations=[])

        metrics = gemini.get_metrics()
        assert metrics["attempts"] == 3
        assert metrics["successes"] == 2
        assert metrics["failures"] == 1

        print("PASS: Multiple requests counted correctly.")

        await gemini.close()

        print("\nAll Gemini instrumentation tests passed.")


if __name__ == "__main__":
    asyncio.run(run_test())
