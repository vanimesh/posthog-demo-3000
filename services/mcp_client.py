import os
from pathlib import Path
from contextlib import asynccontextmanager

import httpx2
from dotenv import load_dotenv
from mcp import Client
from mcp.client.streamable_http import streamable_http_client


# Load environment variables
ENV_PATH = Path(__file__).resolve().parents[1] / ".env"
load_dotenv(ENV_PATH)

API_KEY = os.getenv("POSTHOG_MCP_API_KEY")
PROJECT_ID = os.getenv("POSTHOG_PROJECT_ID")

if not API_KEY or not PROJECT_ID:
    raise RuntimeError(
        "Missing POSTHOG_MCP_API_KEY or POSTHOG_PROJECT_ID"
    )


MCP_ENDPOINT = (
    "https://mcp.posthog.com/mcp"
    "?mode=tools"
    "&readonly=true"
    f"&project_id={PROJECT_ID}"
    "&features=product_analytics,insights,events,sql,data_schema"
)


@asynccontextmanager
async def posthog_mcp_connection():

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
            MCP_ENDPOINT,
            http_client=http_client
        )

        async with Client(transport) as client:
            yield client