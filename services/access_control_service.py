
import requests


class PostHogApiProjectAccessProvider:
    """Retrieves a user's accessible projects from the PostHog API."""

    def __init__(self, api_base, organization_id, api_key):
        if not api_key:
            raise RuntimeError("PH_PERSONAL_API_KEY is missing")

        self.api_base = api_base.rstrip("/")
        self.organization_id = organization_id
        self.api_key = api_key

    def get_accessible_projects(self, email):
        if not email or not email.strip():
            raise ValueError("A valid user email is required")

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        with requests.Session() as client:
            client.headers.update(headers)

            # Find the exact organisation membership for this email.
            response = client.get(
                f"{self.api_base}/api/organizations/"
                f"{self.organization_id}/members/",
                params={"search": email, "limit": 100},
                timeout=30,
            )
            response.raise_for_status()

            members = response.json().get("results", [])

            matching_members = [
                member for member in members
                if member.get("user", {}).get("email", "").lower()
                == email.strip().lower()
            ]

            if not matching_members:
                return []

            if len(matching_members) != 1:
                raise RuntimeError("Ambiguous PostHog membership")

            membership_id = matching_members[0]["id"]

            # Retrieve project access and select only this membership.
            response = client.get(
                f"{self.api_base}/api/organizations/"
                f"{self.organization_id}/members/project_access/",
                timeout=30,
            )
            response.raise_for_status()

            access_records = response.json().get("results", [])

            matching_access = next(
                (
                    item for item in access_records
                    if item.get("organization_membership_id")
                    == membership_id
                ),
                None,
            )

            if not matching_access:
                return []

            return [
                {
                    "project_id": project["team_id"],
                    "project_name": project["team_name"],
                    "access_level": project["access_level"],
                }
                for project in matching_access.get("projects", [])
            ]


class AccessControlService:
    """Application-facing access-control interface."""

    def __init__(self, provider):
        self.provider = provider

    def get_accessible_projects(self, email):
        return self.provider.get_accessible_projects(email)

    def has_project_access(self, email, project_id):
        accessible_projects = self.get_accessible_projects(email)

        return any(
            str(project["project_id"]) == str(project_id)
            for project in accessible_projects
        )
