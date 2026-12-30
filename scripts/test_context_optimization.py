
from services.progressive_agent_service import (
    compact_tool_result,
    get_call_fingerprint,
)


def test_duplicate_detection():

    first = {
        "event": "subscription_purchased",
        "date_from": "-7d",
        "context": "First request",
        "conversation_id": "abc",
    }

    second = {
        "event": "subscription_purchased",
        "date_from": "-7d",
        "context": "Different explanation",
        "conversation_id": "xyz",
    }

    first_hash = get_call_fingerprint(
        "query_trends",
        first,
    )

    second_hash = get_call_fingerprint(
        "query_trends",
        second,
    )

    assert first_hash == second_hash

    print("PASS: Transport/context fields ignored.")


def test_meaningful_argument_difference():

    first = {
        "event": "subscription_purchased",
        "date_from": "-7d",
    }

    second = {
        "event": "subscription_purchased",
        "date_from": "-30d",
    }

    first_hash = get_call_fingerprint(
        "query_trends",
        first,
    )

    second_hash = get_call_fingerprint(
        "query_trends",
        second,
    )

    assert first_hash != second_hash

    print("PASS: Meaningful argument changes detected.")


def test_result_compaction():

    large_result = {
        "success": True,
        "content": [
            {
                "type": "text",
                "text": "A" * 20000,
            }
        ],
    }

    compacted = compact_tool_result(
        large_result,
        max_chars=1000,
    )

    assert compacted["truncated"] is True
    assert compacted["original_characters"] > 1000
    assert "partial_result" in compacted

    print("PASS: Large result compacted.")


if __name__ == "__main__":

    test_duplicate_detection()
    test_meaningful_argument_difference()
    test_result_compaction()

    print("\nAll context optimization tests passed.")
