from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from worker.planner.agent import ask_planner


def test_successful_response():
    client = Mock()
    client.responses.create.return_value = SimpleNamespace(
        status="completed", output_text="Quantos gNBs pretendes?"
    )
    assert ask_planner(client, "test-model", "Quero dois UEs") == "Quantos gNBs pretendes?"
    client.responses.create.assert_called_once()
    arguments = client.responses.create.call_args.kwargs
    assert arguments["input"] == "Quero dois UEs"
    assert arguments["model"] == "test-model"
    assert arguments["store"] is False
    assert arguments["max_output_tokens"] == 1500


def test_empty_request_does_not_call_api():
    client = Mock()
    with pytest.raises(ValueError):
        ask_planner(client, "test-model", "  ")
    client.responses.create.assert_not_called()


@pytest.mark.parametrize("status,text", [("incomplete", "partial"), ("completed", "")])
def test_unusable_response_is_rejected(status, text):
    client = Mock()
    client.responses.create.return_value = SimpleNamespace(status=status, output_text=text)
    with pytest.raises(RuntimeError):
        ask_planner(client, "test-model", "Quero uma rede")
