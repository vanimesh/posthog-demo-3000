import os
import json
import requests
from dotenv import load_dotenv

load_dotenv()

API_KEY = os.getenv("PH_PERSONAL_API_KEY")
BASE_URL = "https://eu.posthog.com"

if not API_KEY:
    raise RuntimeError("PH_PERSONAL_API_KEY not found in .env")

headers = {
    "Authorization": f"Bearer {API_KEY}",
    "Content-Type": "application/json",
}

session = requests.Session()
session.headers.update(headers)


def get_api(path, params=None):
    url = f"{BASE_URL}{path}"
    response = session.get(url, params=params, timeout=30)

    print(f"\nGET {response.url}")
    print("HTTP status:", response.status_code)

    response.raise_for_status()
    return response.json()


def main():
    # Step 1: Find organisations accessible to your API key.
    organisations = get_api("/api/organizations/")

    org_results = organisations.get("results", organisations)
    if isinstance(org_results, dict):
        org_results = [org_results]

    print("\nORGANISATIONS")
    for org in org_results:
        print({
            "id": org.get("id"),
            "name": org.get("name"),
        })

    if not org_results:
        print("No organisations returned.")
        return

    # Step 2: Select the organisation and search for a member.
    org_id = input("\nEnter the organisation ID: ").strip()
    email = input("Enter the PostHog user's email: ").strip()

    members = get_api(
        f"/api/organizations/{org_id}/members/",
        params={"search": email, "limit": 100},
    )

    print("\nMATCHING MEMBERS")
    print(json.dumps(members, indent=2)[:12000])

    # Step 3: Retrieve organisation project-access information.
    access = get_api(
        f"/api/organizations/{org_id}/members/project_access/",
    )

    print("\nPROJECT ACCESS RESPONSE")
    print(json.dumps(access, indent=2)[:20000])


if __name__ == "__main__":
    main()