
import asyncio
import traceback

from services.agent_service import ask_posthog


async def main():

    question = (
        "How many subscription purchases happened "
        "in the last 7 days? Show the daily breakdown "
        "and the total."
    )

    print("=" * 60)
    print("GEMINI + POSTHOG MCP AGENT TEST")
    print("=" * 60)

    print("\nUser question:")
    print(question)

    try:

        print("\nStarting agent...\n")

        answer = await ask_posthog(question)

        print("\n" + "=" * 60)
        print("FINAL ANSWER")
        print("=" * 60)

        print(answer)

        print("\n" + "=" * 60)
        print("TEST COMPLETED")
        print("=" * 60)

    except Exception as exc:

        print("\nAGENT EXECUTION FAILED")
        print(f"Error: {exc}")

        traceback.print_exc()


if __name__ == "__main__":
    asyncio.run(main())
