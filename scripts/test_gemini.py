import os
import time
import json
from pathlib import Path

import httpx
from dotenv import load_dotenv


# Load .env from project root
PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env")


def main():

    api_key = os.getenv("GEMINI_API_KEY")
    model = os.getenv("GEMINI_MODEL", "gemini-helium")

    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is missing from .env")

    url = (
        f"https://generativelanguage.googleapis.com/"
        f"v1beta/models/{model}:generateContent"
    )

    headers = {
        "x-goog-api-key": api_key,
        "Content-Type": "application/json"
    }

    payload = {
        "contents": [
            {
                "role": "user",
                "parts": [
                    {
                        "text": "Reply with exactly: GEMINI_OK"
                    }
                ]
            }
        ],
        "generationConfig": {
            "maxOutputTokens": 32,
            "thinkingConfig": {
                "thinkingLevel": "MINIMAL"
            }
        }
    }

    print("Step 1: Calling Gemini REST API...", flush=True)
    print(f"Model: {model}", flush=True)

    try:
        start = time.time()

        with httpx.Client(
            timeout=httpx.Timeout(60.0, connect=15.0),
            trust_env=True
        ) as client:

            response = client.post(
                url,
                headers=headers,
                json=payload
            )

        elapsed = time.time() - start

        print(f"\nHTTP Status: {response.status_code}")
        print(f"Response time: {elapsed:.2f} seconds")

        try:
            data = response.json()
        except ValueError:
            print(response.text[:3000])
            return

        if response.status_code != 200:
            print("\nAPI Error:")
            print(json.dumps(data, indent=2))
            return

        print("\nGemini response:")

        for candidate in data.get("candidates", []):
            for part in candidate.get("content", {}).get("parts", []):
                if "text" in part:
                    print(part["text"])

    except httpx.TimeoutException as exc:
        print("\nHTTP request timed out.")
        print(type(exc).__name__, str(exc))

    except httpx.RequestError as exc:
        print("\nNetwork/request error.")
        print(type(exc).__name__, str(exc))


if __name__ == "__main__":
    main()