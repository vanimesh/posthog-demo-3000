import os
from pathlib import Path
from contextlib import asynccontextmanager
from urllib.parse import urlencode

import httpx2
from dotenv import load_dotenv
from mcp import Client
from mcp.client.streamable_http import streamable_http_client


# Load environment variables from the project root.
ENV_PATH = Path(__file__).resolve().parents[1] / ".env"
load_dotenv(ENV_PATH)

API_KEY = os.getenv("POSTHOG_MCP_API_KEY")


def build_mcp_endpoint(project_id: int) -> str:
    """Build an MCP endpoint for the explicitly selected PostHog project."""
    try:
        normalized_project_id = int(project_id)
    except (TypeError, ValueError) as exc:
        raise ValueError("A valid PostHog project ID is required.") from exc

    if normalized_project_id <= 0:
        raise ValueError("PostHog project ID must be a positive integer.")

    query = urlencode({
        "mode": "tools",
        "readonly": "true",
        "project_id": normalized_project_id,
        "features": "product_analytics,insights,events,sql,data_schema",
    })
    return f"https://mcp.posthog.com/mcp?{query}"


@asynccontextmanager
async def posthog_mcp_connection(project_id: int):
    """Open an MCP connection scoped to the selected project."""
    if not API_KEY:
        raise RuntimeError("POSTHOG_MCP_API_KEY is missing")

    endpoint = build_mcp_endpoint(project_id)

    headers = {
        "Authorization": f"Bearer {API_KEY}"
    }

    timeout = httpx2.Timeout(
        30.0,
        read=300.0
    )

    async with httpx2.AsyncClient(
        headers=headers,
        timeout=timeout
    ) as http_client:

        transport = streamable_http_client(
            endpoint,
            http_client=http_client
        )

        async with Client(transport) as client:
            yield client
