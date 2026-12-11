import json

import pytest

from app.services.llm import AISettings, LLMUnavailable, OllamaProvider


def test_generation_retries_invalid_json_once_without_changing_sources(monkeypatch):
    replies = iter([
        "{\"claims\":[",
        json.dumps({"claims": [], "evidence_gaps": []}),
    ])
    payloads = []

    class Response:
        def __init__(self, content):
            self.content = content

        def raise_for_status(self):
            pass

        def json(self):
            return {"message": {"content": self.content}}

    def post(_url, *, json, timeout):
        payloads.append(json)
        return Response(next(replies))

    monkeypatch.setattr("app.services.llm.httpx.post", post)
    provider = OllamaProvider(AISettings(provider="ollama", ollama_model="qwen3.5:4b"))
    evidence = [{"evidence_id": 17, "text": "verified source excerpt"}]

    result = provider.generate("question", evidence, True, "record")

    assert result == {"claims": [], "evidence_gaps": []}
    assert len(payloads) == 2
    assert [payload["keep_alive"] for payload in payloads] == [0, 0]
    assert payloads[0]["messages"][-1] == payloads[1]["messages"][-1]
    assert payloads[1]["messages"][1]["role"] == "system"


def test_generation_rejects_invalid_shape_after_single_retry(monkeypatch):
    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"message": {"content": '{"answer":"unsupported"}'} }

    calls = 0

    def post(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        return Response()

    monkeypatch.setattr("app.services.llm.httpx.post", post)
    provider = OllamaProvider(AISettings(provider="ollama", ollama_model="qwen3.5:4b"))

    with pytest.raises(LLMUnavailable, match="after one retry"):
        provider.generate("question", [], True, None)

    assert calls == 2


def test_effective_generation_budget_is_reported_after_environment_clamp(monkeypatch):
    monkeypatch.setenv("AI_OUTPUT_TOKENS", "256")

    settings = AISettings.from_environment()

    assert settings.output_tokens == 512
    assert settings.memory_profile["output_tokens"] == 512


def test_ollama_residency_requires_explicit_configuration(monkeypatch):
    monkeypatch.setenv("OLLAMA_KEEP_ALIVE", "  ")
    assert AISettings.from_environment().keep_alive == 0

    monkeypatch.setenv("OLLAMA_KEEP_ALIVE", "30s")
    assert AISettings.from_environment().keep_alive == "30s"


@pytest.mark.parametrize("score", [None, "bad", float("nan"), float("-inf"), True])
def test_decision_rejects_invalid_candidate_scores(monkeypatch, score):
    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"logprobs": [{"top_logprobs": [{"token": "A", "logprob": score}]}]}

    monkeypatch.setattr("app.services.llm.httpx.post", lambda *args, **kwargs: Response())
    provider = OllamaProvider(AISettings(provider="ollama", ollama_model="gemma4:12b"))
    with pytest.raises(LLMUnavailable, match="invalid candidate score"):
        provider.decide_choice({}, "Choose", [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}])
