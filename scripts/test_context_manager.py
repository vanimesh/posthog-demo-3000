
from google.genai import types

from services.context_manager import RollingContextManager


def make_content(role, text):

    return types.Content(
        role=role,
        parts=[
            types.Part.from_text(text=text)
        ],
    )


def test_initial_context():

    initial = [
        make_content("user", "Original analytics question")
    ]

    manager = RollingContextManager(initial)

    contents = manager.build_contents()

    assert len(contents) == 1
    assert contents[0] is initial[0]

    print("PASS: Original user context preserved.")


def test_latest_interaction_preserved():

    initial = [
        make_content("user", "Original question")
    ]

    manager = RollingContextManager(initial)

    model_call = make_content(
        "model",
        "First tool call placeholder",
    )

    tool_response = make_content(
        "user",
        "First tool response placeholder",
    )

    manager.record_interaction(
        model_content=model_call,
        function_response_content=tool_response,
        summary_text="First tool returned 3 events.",
    )

    contents = manager.build_contents()

    assert len(contents) == 3
    assert contents[1] is model_call
    assert contents[2] is tool_response

    print("PASS: Latest native interaction preserved.")


def test_previous_interaction_archived():

    initial = [
        make_content("user", "Original question")
    ]

    manager = RollingContextManager(initial)

    first_model = make_content(
        "model",
        "First model interaction",
    )

    first_response = make_content(
        "user",
        "First tool response",
    )

    manager.record_interaction(
        first_model,
        first_response,
        "First tool returned 3 subscription events.",
    )

    second_model = make_content(
        "model",
        "Second model interaction",
    )

    second_response = make_content(
        "user",
        "Second tool response",
    )

    manager.record_interaction(
        second_model,
        second_response,
        "Second tool returned daily trend data.",
    )

    contents = manager.build_contents()

    assert len(contents) == 4

    # Original user question.
    assert contents[0] is initial[0]

    # Archived summary of the first interaction.
    archived_text = contents[1].parts[0].text

    assert "3 subscription events" in archived_text

    # Latest native interaction.
    assert contents[2] is second_model
    assert contents[3] is second_response

    # First native interaction should no longer be present.
    assert first_model not in contents
    assert first_response not in contents

    print("PASS: Older interaction archived.")
    print("PASS: Latest interaction retained.")


def test_multiple_archived_interactions():

    initial = [
        make_content("user", "Original question")
    ]

    manager = RollingContextManager(initial)

    for number in range(1, 4):

        model_content = make_content(
            "model",
            f"Model interaction {number}",
        )

        response_content = make_content(
            "user",
            f"Tool response {number}",
        )

        manager.record_interaction(
            model_content,
            response_content,
            f"Summary of interaction {number}",
        )

    contents = manager.build_contents()

    assert manager.get_archive_count() == 2
    assert len(contents) == 4

    archived_text = contents[1].parts[0].text

    assert "Summary of interaction 1" in archived_text
    assert "Summary of interaction 2" in archived_text

    assert contents[2].parts[0].text == "Model interaction 3"
    assert contents[3].parts[0].text == "Tool response 3"

    print("PASS: Multiple older interactions archived.")


if __name__ == "__main__":

    test_initial_context()
    test_latest_interaction_preserved()
    test_previous_interaction_archived()
    test_multiple_archived_interactions()

    print("\nAll rolling context tests passed.")
