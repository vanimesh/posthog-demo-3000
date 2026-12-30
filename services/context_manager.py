
from google.genai import types


class RollingContextManager:
    """
    Maintains a rolling Gemini conversation context.

    Preserves:
    1. Original user question and catalogue.
    2. Bounded summaries of older interactions.
    3. Latest native function-call/response exchange.
    """

    def __init__(
        self,
        initial_contents: list,
        max_archive_chars: int = 12000,
    ):

        self.initial_contents = list(initial_contents)
        self.max_archive_chars = max_archive_chars

        self.archived_summaries = []
        self.latest_interaction = []
        self.latest_interaction_summary = None

    def record_interaction(
        self,
        model_content,
        function_response_content,
        summary_text: str,
    ) -> None:

        # Archive the previous interaction summary.
        if self.latest_interaction_summary:

            self.archived_summaries.append(
                self.latest_interaction_summary
            )

        # Keep only the latest native exchange.
        self.latest_interaction = [
            model_content,
            function_response_content,
        ]

        self.latest_interaction_summary = summary_text

        self._enforce_archive_limit()

    def _enforce_archive_limit(self) -> None:
        """
        Remove oldest summaries when the archive exceeds
        the configured character limit.
        """

        while (
            self.archived_summaries
            and len(self._render_archive())
            > self.max_archive_chars
        ):

            self.archived_summaries.pop(0)

    def _render_archive(self) -> str:

        return "\n\n".join(
            self.archived_summaries
        )

    def build_contents(self) -> list:
        """
        Build the context for the next Gemini request.
        """

        contents = list(self.initial_contents)

        if self.archived_summaries:

            archive_text = (
                "Previously completed tool interactions:\n\n"
                + self._render_archive()
            )

            contents.append(
                types.Content(
                    role="user",
                    parts=[
                        types.Part.from_text(
                            text=archive_text
                        )
                    ],
                )
            )

        contents.extend(self.latest_interaction)

        return contents

    def get_archive_count(self) -> int:

        return len(self.archived_summaries)

    def get_archive_characters(self) -> int:

        return len(self._render_archive())
