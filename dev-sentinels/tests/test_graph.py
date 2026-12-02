import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("GEMINI_API_KEY", "test-api-key")

from app.agents import graph
from app.config import Settings


def _settings(mode="multi_agent", retries=3):
    return SimpleNamespace(
        GEMINI_MODEL="gemini-primary",
        GEMINI_FALLBACK_MODEL="gemini-fallback",
        LLM_MAX_RETRIES=retries,
        REVIEW_MODE=mode,
    )


def test_model_defaults_and_retry_range():
    settings = Settings(_env_file=None, GEMINI_API_KEY="test-api-key")

    assert settings.GEMINI_MODEL == "gemini-3.5-flash-lite"
    assert settings.GEMINI_FALLBACK_MODEL == "gemini-3.5-flash"
    assert settings.LLM_MAX_RETRIES == 3
    assert settings.REVIEW_MODE == "multi_agent"
    with pytest.raises(ValueError):
        Settings(_env_file=None, GEMINI_API_KEY="test-api-key", LLM_MAX_RETRIES=7)


@pytest.mark.asyncio
async def test_retry_uses_exponential_backoff_then_recovers(monkeypatch):
    settings = _settings(retries=3)
    monkeypatch.setattr(graph, "get_settings", lambda: settings)
    delays = []

    async def record_sleep(delay):
        delays.append(delay)

    monkeypatch.setattr(graph.asyncio, "sleep", record_sleep)
    monkeypatch.setattr(graph.random, "uniform", lambda _start, _end: 0)

    class FakeLLM:
        def __init__(self):
            self.calls = 0

        async def ainvoke(self, _messages):
            self.calls += 1
            if self.calls < 3:
                raise RuntimeError("503 UNAVAILABLE")
            return SimpleNamespace(content="  Recovered review  ")

    llm = FakeLLM()
    monkeypatch.setattr(graph, "_get_llm", lambda _model: llm)

    result = await graph._invoke_with_retry_and_fallback("system", "user")

    assert result == "Recovered review"
    assert delays == [1.5, 3.0]


@pytest.mark.asyncio
async def test_primary_exhaustion_uses_fallback_model(monkeypatch):
    settings = _settings(retries=2)
    monkeypatch.setattr(graph, "get_settings", lambda: settings)

    async def no_wait(_delay):
        return None

    monkeypatch.setattr(graph.asyncio, "sleep", no_wait)
    models = []

    class FakeLLM:
        def __init__(self, model):
            self.model = model

        async def ainvoke(self, _messages):
            if self.model == settings.GEMINI_MODEL:
                raise RuntimeError("429 RESOURCE_EXHAUSTED")
            return SimpleNamespace(content="Fallback review")

    def create_llm(model):
        models.append(model)
        return FakeLLM(model)

    monkeypatch.setattr(graph, "_get_llm", create_llm)

    result = await graph._invoke_with_retry_and_fallback("system", "user")

    assert result == "Fallback review"
    assert models == [
        "gemini-primary",
        "gemini-primary",
        "gemini-fallback",
    ]


@pytest.mark.asyncio
async def test_model_not_found_fails_over_without_retries(monkeypatch):
    settings = _settings(retries=3)
    monkeypatch.setattr(graph, "get_settings", lambda: settings)
    calls = []

    class FakeLLM:
        def __init__(self, model):
            self.model = model

        async def ainvoke(self, _messages):
            calls.append(self.model)
            if self.model == settings.GEMINI_MODEL:
                raise RuntimeError("404 NOT_FOUND: model unavailable")
            return SimpleNamespace(content="Fallback model review")

    monkeypatch.setattr(graph, "_get_llm", FakeLLM)

    result = await graph._invoke_with_retry_and_fallback("system", "user")

    assert result == "Fallback model review"
    assert calls == ["gemini-primary", "gemini-fallback"]


@pytest.mark.asyncio
async def test_final_failure_returns_clean_markdown_warning(monkeypatch):
    settings = _settings(retries=1)
    monkeypatch.setattr(graph, "get_settings", lambda: settings)

    class FailedLLM:
        async def ainvoke(self, _messages):
            raise ValueError("{'error': {'message': 'provider payload'}}")

    monkeypatch.setattr(graph, "_get_llm", lambda _model: FailedLLM())

    result = await graph._invoke_with_retry_and_fallback("system", "user")

    assert result.startswith("⚠️ **AI review unavailable.**")
    assert "provider payload" not in result
    assert "gemini-fallback" in result


@pytest.mark.asyncio
async def test_structured_helper_returns_validated_review(monkeypatch):
    settings = _settings()
    monkeypatch.setattr(graph, "get_settings", lambda: settings)

    class StructuredChain:
        async def ainvoke(self, _messages):
            return {
                "bug_review": "Bug review",
                "security_review": "Security review",
                "refactoring_review": "Refactoring review",
            }

    class FakeLLM:
        def with_structured_output(self, schema):
            assert schema is graph.StructuredPRReview
            return StructuredChain()

    monkeypatch.setattr(graph, "_get_llm", lambda _model: FakeLLM())

    result = await graph._invoke_with_retry_and_fallback(
        "system",
        "user",
        structured_output=True,
    )

    assert result == graph.StructuredPRReview(
        bug_review="Bug review",
        security_review="Security review",
        refactoring_review="Refactoring review",
    )


def test_list_response_content_is_normalized():
    assert graph._normalize_response_content(
        [" first ", {"type": "text", "text": "second"}, {"type": "image", "data": "ignored"}]
    ) == "first\nsecond"


def _initial_state():
    return {
        "repo_name": "owner/repository",
        "pr_number": 12,
        "pr_title": "Add feature",
        "pr_author": "contributor",
        "diff_text": "diff --git a/file.py b/file.py",
        "bug_review": None,
        "security_review": None,
        "refactoring_review": None,
        "final_summary": None,
        "error": None,
    }


@pytest.mark.asyncio
async def test_multi_agent_graph_populates_markdown_summary(monkeypatch):
    monkeypatch.setattr(graph, "get_settings", lambda: _settings("multi_agent"))
    calls = []

    async def fake_invoke(system_prompt, _user_prompt, *, structured_output=False):
        assert not structured_output
        calls.append(system_prompt)
        return f"Review {len(calls)}"

    monkeypatch.setattr(graph, "_invoke_with_retry_and_fallback", fake_invoke)
    result = await graph.build_review_graph("multi_agent").ainvoke(_initial_state())

    assert len(calls) == 3
    assert "LangGraph Multi Agent Sentinel Workflow" in result["final_summary"]
    assert "### 1. 🐛 Bug & Logic Analysis\nReview 1" in result["final_summary"]
    assert "### 2. 🔒 Security & Secrets Audit\nReview 2" in result["final_summary"]
    assert "### 3. 🚀 Refactoring & Performance Optimizations\nReview 3" in result["final_summary"]


@pytest.mark.asyncio
async def test_single_call_graph_uses_structured_review_and_markdown(monkeypatch):
    monkeypatch.setattr(graph, "get_settings", lambda: _settings("single_call"))
    calls = []

    async def fake_invoke(_system_prompt, _user_prompt, *, structured_output=False):
        calls.append(structured_output)
        return graph.StructuredPRReview(
            bug_review="No bugs",
            security_review="No security issues",
            refactoring_review="No changes suggested",
        )

    monkeypatch.setattr(graph, "_invoke_with_retry_and_fallback", fake_invoke)
    result = await graph.build_review_graph("single_call").ainvoke(_initial_state())

    assert calls == [True]
    assert "LangGraph Single Call Sentinel Workflow" in result["final_summary"]
    assert "### 1. 🐛 Bug & Logic Analysis\nNo bugs" in result["final_summary"]
    assert "### 2. 🔒 Security & Secrets Audit\nNo security issues" in result["final_summary"]
    assert "### 3. 🚀 Refactoring & Performance Optimizations\nNo changes suggested" in result["final_summary"]
