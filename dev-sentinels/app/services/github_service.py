"""
GitHub Service module.
Handles interaction with GitHub REST API:
- Fetching Pull Request unified diffs
- Posting review comments to Pull Requests
"""

import logging
from typing import Optional
import httpx

from app.config import get_settings
from app.services.diff_filter import filter_review_diff

logger = logging.getLogger(__name__)
REVIEW_MARKER = "<!-- devsentinels-review -->"
GITHUB_API_URL = "https://api.github.com"


class GitHubService:
    """
    Service client for interacting with GitHub Pull Requests and Comments.
    """

    def __init__(self, token: Optional[str] = None):
        settings = get_settings()
        self.token = token or settings.GITHUB_TOKEN

    def _api_headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "DevSentinels-PR-Reviewer",
        }

    async def fetch_pr_diff(self, repo_full_name: str, pr_number: int) -> str:
        """
        Fetches raw git diff for a specific Pull Request via GitHub REST API with custom Accept header.

        Args:
            repo_full_name: e.g. "octocat/Hello-World"
            pr_number: Pull request integer number

        Returns:
            Unified diff text string.
        """
        url = f"{GITHUB_API_URL}/repos/{repo_full_name}/pulls/{pr_number}"
        headers = self._api_headers()
        headers["Accept"] = "application/vnd.github.v3.diff"

        async with httpx.AsyncClient(timeout=30.0) as http_client:
            response = await http_client.get(url, headers=headers)
            if response.status_code != 200:
                logger.error(
                    f"Failed to fetch PR diff for {repo_full_name}#{pr_number}: "
                    f"Status {response.status_code} - {response.text}"
                )
                response.raise_for_status()

            return filter_review_diff(response.text)

    async def post_pr_comment(self, repo_full_name: str, pr_number: int, comment_body: str) -> bool:
        """
        Updates the existing DevSentinels PR comment or creates one if absent.

        Args:
            repo_full_name: Repository name with owner (e.g. 'owner/repo')
            pr_number: PR ID number
            comment_body: Markdown content to post

        Returns:
            True if the comment was updated or created, False otherwise.
        """
        comments_url = (
            f"{GITHUB_API_URL}/repos/{repo_full_name}/issues/{pr_number}/comments"
        )
        try:
            async with httpx.AsyncClient(timeout=30.0) as http_client:
                page = 1
                existing_comment_url = None
                while True:
                    response = await http_client.get(
                        comments_url,
                        headers=self._api_headers(),
                        params={"per_page": 100, "page": page},
                    )
                    response.raise_for_status()
                    comments = response.json()
                    if not isinstance(comments, list):
                        logger.error(
                            "Unexpected comments response for %s#%s",
                            repo_full_name,
                            pr_number,
                        )
                        return False

                    for comment in comments:
                        if (
                            isinstance(comment, dict)
                            and isinstance(comment.get("body"), str)
                            and REVIEW_MARKER in comment["body"]
                            and comment.get("id") is not None
                        ):
                            existing_comment_url = (
                                f"{GITHUB_API_URL}/repos/{repo_full_name}/"
                                f"issues/comments/{comment['id']}"
                            )
                            break

                    if existing_comment_url or len(comments) < 100:
                        break
                    page += 1

                if existing_comment_url:
                    response = await http_client.patch(
                        existing_comment_url,
                        headers=self._api_headers(),
                        json={"body": comment_body},
                    )
                    action = "updated"
                else:
                    response = await http_client.post(
                        comments_url,
                        headers=self._api_headers(),
                        json={"body": comment_body},
                    )
                    action = "created"
                response.raise_for_status()

            logger.info(
                "Successfully %s DevSentinels review on %s#%s",
                action,
                repo_full_name,
                pr_number,
            )
            return True
        except httpx.HTTPError as err:
            logger.error(
                "GitHub API error updating review comment on %s#%s: %s",
                repo_full_name,
                pr_number,
                err,
            )
            return False

