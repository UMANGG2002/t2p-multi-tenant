"""The standalone worker command: it refuses to start without a model configured."""

import pytest

from t2p.tools import worker


def test_it_stops_with_an_explanation_when_no_model_is_configured(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("LLM_MODEL", "")

    assert worker.main() == 2

    message = capsys.readouterr().err
    assert "LLM_MODEL is not set" in message
    assert "provider:model" in message
