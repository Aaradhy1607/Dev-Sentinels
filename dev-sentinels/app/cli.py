"""Run a DevSentinels pull request review locally."""

import argparse
import asyncio
import subprocess
import sys
from pathlib import Path

from app.services.diff_filter import filter_review_diff


def _read_diff(diff_file: str | None) -> str:
    if diff_file:
        return filter_review_diff(Path(diff_file).read_text(encoding="utf-8"))
    result = subprocess.run(
        ["git", "diff"],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return filter_review_diff(result.stdout)


async def _review(diff_text: str) -> str:
    from app.agents.graph import PRReviewState, review_graph

    state: PRReviewState = {
        "repo_name": Path.cwd().name,
        "pr_number": 0,
        "pr_title": "Local diff review",
        "pr_author": "local",
        "diff_text": diff_text,
        "bug_review": None,
        "security_review": None,
        "refactoring_review": None,
        "final_summary": None,
        "error": None,
    }
    result = await review_graph.ainvoke(state)
    return result["final_summary"] or "⚠️ **Review failed.** No summary was generated."


def main() -> int:
    parser = argparse.ArgumentParser(description="Review a local git diff with DevSentinels.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    review_parser = subparsers.add_parser("review", help="Review a diff file or the current git diff.")
    review_parser.add_argument("--diff-file", help="Path to a unified diff file; defaults to `git diff`.")
    args = parser.parse_args()

    try:
        diff_text = _read_diff(args.diff_file)
    except (OSError, subprocess.CalledProcessError) as exc:
        parser.error(f"Could not read diff: {exc}")
    if not diff_text.strip():
        parser.error("The diff is empty. Provide --diff-file or create local changes.")

    try:
        print(asyncio.run(_review(diff_text)))
    except KeyboardInterrupt:
        print("Review cancelled.", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
