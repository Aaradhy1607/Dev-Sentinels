"""
LangGraph Multi-Agent Workflow for PR Review and Security Auditing.
Orchestrates Bug Analysis, Security Audit, Refactoring Analysis, and Final Aggregation.
"""

import asyncio
import logging
import os
import random
from typing import TypedDict, Optional, Union

from pydantic import BaseModel
from langchain_core.messages import SystemMessage, HumanMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.graph import StateGraph, END

from app.config import get_settings
from app.agents.prompts import (
    BUG_LOGIC_PROMPT,
    SECURITY_PROMPT,
    REFACTORING_PROMPT,
    SINGLE_CALL_REVIEW_PROMPT,
)

logger = logging.getLogger(__name__)


class StructuredPRReview(BaseModel):
    bug_review: str
    security_review: str
    refactoring_review: str


class PRReviewState(TypedDict):
    """
    State tracking schema throughout the LangGraph workflow execution.
    """
    repo_name: str
    pr_number: int
    pr_title: str
    pr_author: str
    diff_text: str
    bug_review: Optional[str]
    security_review: Optional[str]
    refactoring_review: Optional[str]
    final_summary: Optional[str]
    error: Optional[str]


def _get_llm(model: Optional[str] = None) -> ChatGoogleGenerativeAI:
    """
    Helper to instantiate Gemini LLM client with configured settings.
    """
    settings = get_settings()
    api_key = os.getenv("GEMINI_API_KEY") or settings.GEMINI_API_KEY
    return ChatGoogleGenerativeAI(
        model=model or settings.GEMINI_MODEL,
        google_api_key=api_key,
        temperature=0.2,
    )


def _is_transient_error(exc: Exception) -> bool:
    details = [str(exc), type(exc).__name__]
    for attribute in ("status_code", "code"):
        value = getattr(exc, attribute, None)
        if value is not None:
            details.append(str(value))
    response = getattr(exc, "response", None)
    if response is not None and getattr(response, "status_code", None) is not None:
        details.append(str(response.status_code))
    message = " ".join(details).lower()
    return any(
        marker in message
        for marker in ("503", "429", "unavailable", "resource_exhausted", "overloaded", "timeout")
    )


def _is_model_unavailable_error(exc: Exception) -> bool:
    details = [str(exc), type(exc).__name__]
    for attribute in ("status_code", "code"):
        value = getattr(exc, attribute, None)
        if value is not None:
            details.append(str(value))
    response = getattr(exc, "response", None)
    if response is not None and getattr(response, "status_code", None) is not None:
        details.append(str(response.status_code))
    message = " ".join(details).lower()
    return "404" in message or "not_found" in message or "not found" in message


def _normalize_response_content(content: object) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        text_blocks = []
        for block in content:
            if isinstance(block, str):
                text_blocks.append(block)
            elif isinstance(block, dict) and isinstance(block.get("text"), str):
                text_blocks.append(block["text"])
            elif isinstance(getattr(block, "text", None), str):
                text_blocks.append(block.text)
        return "\n".join(text.strip() for text in text_blocks if text.strip())
    return str(content).strip()


async def _invoke_with_retry_and_fallback(
    system_prompt: str,
    user_prompt: str,
    *,
    structured_output: bool = False,
) -> Union[str, StructuredPRReview]:
    settings = get_settings()
    models = [settings.GEMINI_MODEL]
    if settings.GEMINI_FALLBACK_MODEL != settings.GEMINI_MODEL:
        models.append(settings.GEMINI_FALLBACK_MODEL)

    messages = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=user_prompt),
    ]
    for model in models:
        for attempt in range(1, settings.LLM_MAX_RETRIES + 1):
            try:
                llm = _get_llm(model)
                if structured_output:
                    response = await llm.with_structured_output(StructuredPRReview).ainvoke(messages)
                    if isinstance(response, StructuredPRReview):
                        return response
                    return StructuredPRReview.model_validate(response)

                response = await llm.ainvoke(messages)
                return _normalize_response_content(response.content)
            except Exception as exc:
                logger.warning(
                    "Gemini model %s failed on attempt %s/%s (%s)",
                    model,
                    attempt,
                    settings.LLM_MAX_RETRIES,
                    type(exc).__name__,
                )
                if _is_model_unavailable_error(exc):
                    logger.info("Gemini model %s is unavailable; trying the fallback model", model)
                    break
                if not _is_transient_error(exc):
                    break
                if attempt < settings.LLM_MAX_RETRIES:
                    delay = 1.5 * (2 ** (attempt - 1)) + random.uniform(0, 0.5)
                    await asyncio.sleep(delay)

    attempted_models = " and ".join(f"`{model}`" for model in models)
    return (
        "**AI review unavailable.**\n\n"
        f"DevSentinels could not complete this analysis with {attempted_models} after up to "
        f"{settings.LLM_MAX_RETRIES} attempt(s) per model. Check Gemini availability, "
        "API quota, and credentials, then try again."
    )


def _review_user_prompt(state: PRReviewState) -> str:
    return (
        f"Repository: {state['repo_name']}\n"
        f"PR #{state['pr_number']}: {state['pr_title']}\n"
        f"Author: {state['pr_author']}\n\n"
        f"### Code Diff to Analyze:\n```diff\n{state['diff_text']}\n```"
    )


async def bug_logic_agent_node(state: PRReviewState) -> dict:
    """
    Agent Node 1: Detects syntax, logic bugs, unhandled exceptions, and edge conditions.
    """
    review = await _invoke_with_retry_and_fallback(BUG_LOGIC_PROMPT, _review_user_prompt(state))
    return {"bug_review": review}


async def security_agent_node(state: PRReviewState) -> dict:
    """
    Agent Node 2: Audits security vulnerabilities, hardcoded secrets, and OWASP flaws.
    """
    review = await _invoke_with_retry_and_fallback(SECURITY_PROMPT, _review_user_prompt(state))
    return {"security_review": review}


async def refactoring_agent_node(state: PRReviewState) -> dict:
    """
    Agent Node 3: Evaluates clean code standards, optimization, and maintainability.
    """
    review = await _invoke_with_retry_and_fallback(REFACTORING_PROMPT, _review_user_prompt(state))
    return {"refactoring_review": review}


async def single_call_review_node(state: PRReviewState) -> dict:
    review = await _invoke_with_retry_and_fallback(
        SINGLE_CALL_REVIEW_PROMPT,
        _review_user_prompt(state),
        structured_output=True,
    )
    if isinstance(review, StructuredPRReview):
        return review.model_dump()
    return {
        "bug_review": review,
        "security_review": review,
        "refactoring_review": review,
    }


async def aggregator_node(state: PRReviewState, review_mode: Optional[str] = None) -> dict:
    """
    Combines agent reviews into a concise, structured GitHub Markdown comment.
    """
    settings = get_settings()
    mode = (review_mode or settings.REVIEW_MODE).replace("_", " ").title()
    categories = (
        ("Bug & Logic", "bug_review"),
        ("Security & Secrets", "security_review"),
        ("Refactoring & Performance", "refactoring_review"),
    )
    reviews = {}
    statuses = {}

    for label, key in categories:
        review = (state.get(key) or "").strip()
        for emoji in ("🛡️", "🐛", "🔒", "🚀", "⚠️", "✅"):
            review = review.replace(emoji, "")
        review = review.strip()
        if not review or "ai review unavailable" in review.lower():
            statuses[label] = "Unavailable"
            reviews[label] = "Review unavailable."
        elif review.casefold() == "no issues found.":
            statuses[label] = "Pass"
            reviews[label] = "No issues found."
        else:
            statuses[label] = "Action Required"
            if len(review) > 300 or len(review.splitlines()) > 4:
                review = (
                    "<details>\n<summary>View details</summary>\n\n"
                    f"{review}\n\n</details>"
                )
            reviews[label] = review

    status_rows = "\n".join(
        f"| {label} | {statuses[label]} |"
        for label, _key in categories
    )
    sections = "\n\n".join(
        f"### {label}\n\n{reviews[label]}"
        for label, _key in categories
    )
    markdown_summary = f"""<!-- devsentinels-review -->
## DevSentinels PR Review

**PR #{state["pr_number"]}** · **Author:** @{state["pr_author"]} · **Repo:** `{state["repo_name"]}` · **Mode:** {mode}

| Category | Status |
| --- | --- |
{status_rows}

{sections}

DevSentinels · Mode: {mode} · Primary: {settings.GEMINI_MODEL}
"""
    return {"final_summary": markdown_summary}


def build_review_graph(mode: Optional[str] = None):
    """
    Constructs and compiles the LangGraph state graph.
    In single-call mode, one structured review feeds the common Markdown aggregator.
    """
    review_mode = mode or get_settings().REVIEW_MODE
    if review_mode not in ("multi_agent", "single_call"):
        raise ValueError(f"Unsupported review mode: {review_mode}")
    workflow = StateGraph(PRReviewState)

    async def aggregate(state: PRReviewState) -> dict:
        return await aggregator_node(state, review_mode)

    workflow.add_node("aggregator", aggregate)
    if review_mode == "single_call":
        workflow.add_node("single_call_review", single_call_review_node)
        workflow.set_entry_point("single_call_review")
        workflow.add_edge("single_call_review", "aggregator")
    else:
        workflow.add_node("bug_agent", bug_logic_agent_node)
        workflow.add_node("security_agent", security_agent_node)
        workflow.add_node("refactoring_agent", refactoring_agent_node)
        workflow.set_entry_point("bug_agent")
        workflow.add_edge("bug_agent", "security_agent")
        workflow.add_edge("security_agent", "refactoring_agent")
        workflow.add_edge("refactoring_agent", "aggregator")
    workflow.add_edge("aggregator", END)

    return workflow.compile()


# Pre-compiled instance ready for execution
review_graph = build_review_graph()

