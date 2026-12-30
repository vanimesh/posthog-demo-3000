import asyncio
import os

import httpx2
from dotenv import load_dotenv
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from pathlib import Path
import json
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


async def main():
    headers = {
        "Authorization": f"Bearer {API_KEY}"
    }

    timeout = httpx2.Timeout(
        30.0,
        read=300.0
    )

    try:
        async with httpx2.AsyncClient(
            headers=headers,
            timeout=timeout
        ) as http_client:

            transport = streamable_http_client(
                MCP_ENDPOINT,
                http_client=http_client
            )

            async with Client(transport) as client:

                print("Connected to PostHog MCP")

            # Execute trends query
                query_args = {
                    "kind": "TrendsQuery",
                    "series": [
                        {
                            "kind": "EventsNode",
                            "event": "subscription_purchased"
                        }
                    ],
                    "dateRange": {
                        "date_from": "-7d"
                    },
                    "interval": "day"
                }

                result = await client.call_tool(
                    "query-trends",
                    query_args
                )

                print("\n========== POSTHOG TRENDS RESULT ==========")

                if result.is_error:
                    print("Query failed")

                    for item in result.content:
                        if hasattr(item, "text"):
                            print(item.text)

                elif result.structured_content is not None:
                    print(json.dumps(
                        result.structured_content,
                        indent=2,
                        default=str
                    )[:12000])

                else:
                    for item in result.content:
                        if hasattr(item, "text"):
                            print(item.text[:12000])




































                #     # Execute PostHog schema discovery
                # result = await client.call_tool(
                #     "read-data-schema",
                #     {
                #         "kind": "events"
                #     }
                # )

                # print("\n========== POSTHOG EVENT SCHEMA ==========")

                # if result.is_error:
                #     print("Tool execution failed")

                #     for item in result.content:
                #         if hasattr(item, "text"):
                #             print(item.text)

                # elif result.structured_content is not None:
                #     print(
                #         json.dumps(
                #             result.structured_content,
                #             indent=2,
                #             default=str
                #         )[:10000]
                #     )

                # else:
                #     for item in result.content:
                #         if hasattr(item, "text"):
                #             print(item.text[:10000])
















            #     result = await client.list_tools()

            #     print(f"\nDiscovered {len(result.tools)} tools\n")



            # import json

            # keywords = [
            #     "trend",
            #     "schema",
            #     "event",
            #     "funnel",
            #     "retention",
            #     "sql"
            # ]

            # matching_tools = [
            #     tool for tool in result.tools
            #     if any(keyword in tool.name.lower() for keyword in keywords)
            # ]

            # print(f"Total tools available: {len(result.tools)}")
            # print(f"Relevant analytics tools: {len(matching_tools)}")

            # for tool in matching_tools:
            #     print("\n" + "=" * 60)
            #     print("Name:", tool.name)
            #     print("Description:", (tool.description or "")[:350])

            #     schema = getattr(tool, "input_schema", None)

            #     if schema is None:
            #         schema = getattr(tool, "inputSchema", None)

            #     if hasattr(schema, "model_dump"):
            #         schema = schema.model_dump(by_alias=True)

            #     # print("Input schema:")
            #     # print(json.dumps(schema, indent=2, default=str)[:2500])


































                
                # for tool in result.tools:
                #     print(f"Name: {tool.name}")
                #     print(f"Description: {tool.description}")
                #     print("-" * 50)

    except Exception as exc:
        print(
            f"MCP connection failed: "
            f"{type(exc).__name__}: {exc}"
        )
        raise


if __name__ == "__main__":
    asyncio.run(main())