from cliq_terminal.api.live_probe import shape_summary


def test_shape_summary_captures_nested_dicts_and_lists() -> None:
    payload = {
        "chat_id": "123",
        "last_message_info": {"time": "2026-01-01T00:00:00Z", "sender": {"id": "u1"}},
        "participants": [{"id": "u1", "name": "Alex"}],
    }

    summary = shape_summary(payload)

    assert summary["chat_id"] == "str"
    assert summary["last_message_info"]["time"] == "str"
    assert summary["last_message_info"]["sender"]["id"] == "str"
    assert summary["participants"] == [{"id": "str", "name": "str"}]


def test_shape_summary_limits_list_samples_to_first_item() -> None:
    summary = shape_summary([{"id": "1"}, {"id": "2"}])
    assert summary == [{"id": "str"}]
