"""GitHub integration plugin for pull requests, issues, and repositories."""

import requests
from rich.table import Table

from assistant.utils.display import console, print_error, print_info

PLUGIN_NAME = "github"
PLUGIN_VERSION = "1.0"
PLUGIN_DESCRIPTION = "GitHub REST API integration"
PLUGIN_COMMANDS = {
    "/github": "GitHub commands: /github prs, /github issues, /github repos"
}

_BASE_URL = "https://api.github.com"
_TOKEN = ""
_TIMEOUT = 15


def setup(config: dict) -> bool:
    """Initialize GitHub plugin from config and remain available even without token."""
    global _TOKEN

    github_cfg = config.get("github", {}) if isinstance(config, dict) else {}
    token = ""
    if isinstance(github_cfg, dict):
        token = str(github_cfg.get("token", "")).strip()

    _TOKEN = token
    if not _TOKEN:
        print_info("GitHub plugin loaded without token. Add github.token in config.yaml for authenticated requests.")

    return True


def _headers() -> dict:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if _TOKEN:
        headers["Authorization"] = f"Bearer {_TOKEN}"
    return headers


def _get(path: str, params: dict | None = None):
    url = f"{_BASE_URL}{path}"
    try:
        response = requests.get(url, headers=_headers(), params=params or {}, timeout=_TIMEOUT)
        if response.status_code >= 400:
            try:
                payload = response.json()
                message = payload.get("message", f"HTTP {response.status_code}")
            except Exception:
                message = f"HTTP {response.status_code}"
            print_error(f"GitHub API error: {message}")
            return None
        return response.json()
    except Exception as e:
        print_error(f"GitHub request failed: {e}")
        return None


def _print_prs() -> None:
    prs = _get("/search/issues", {"q": "is:open is:pr author:@me", "per_page": 10})
    if not prs or not isinstance(prs, dict):
        return

    items = prs.get("items", [])
    if not items:
        print_info("No open PRs found for the authenticated user.")
        return

    table = Table(title="GitHub Pull Requests")
    table.add_column("Repository", style="cyan")
    table.add_column("Title")
    table.add_column("State", style="green")
    table.add_column("URL", style="blue")

    for pr in items:
        repo_name = str(pr.get("repository_url", "")).split("/repos/")[-1]
        table.add_row(
            repo_name or "-",
            str(pr.get("title", "-")),
            str(pr.get("state", "-")),
            str(pr.get("html_url", "-")),
        )

    console.print(table)


def _print_issues() -> None:
    issues = _get("/search/issues", {"q": "is:open is:issue assignee:@me", "per_page": 10})
    if not issues or not isinstance(issues, dict):
        return

    items = issues.get("items", [])
    if not items:
        print_info("No assigned open issues found.")
        return

    table = Table(title="GitHub Issues")
    table.add_column("Repository", style="cyan")
    table.add_column("Title")
    table.add_column("State", style="yellow")
    table.add_column("URL", style="blue")

    for issue in items:
        repo_name = str(issue.get("repository_url", "")).split("/repos/")[-1]
        table.add_row(
            repo_name or "-",
            str(issue.get("title", "-")),
            str(issue.get("state", "-")),
            str(issue.get("html_url", "-")),
        )

    console.print(table)


def _print_repos() -> None:
    repos = _get("/user/repos", {"sort": "updated", "per_page": 10})
    if repos is None:
        return

    if not isinstance(repos, list) or not repos:
        print_info("No repositories found or access is unavailable.")
        return

    table = Table(title="GitHub Repositories")
    table.add_column("Name", style="cyan")
    table.add_column("Private", style="magenta")
    table.add_column("Updated", style="green")
    table.add_column("URL", style="blue")

    for repo in repos:
        table.add_row(
            str(repo.get("full_name", "-")),
            "yes" if bool(repo.get("private")) else "no",
            str(repo.get("updated_at", "-")),
            str(repo.get("html_url", "-")),
        )

    console.print(table)


def handle_command(command: str, args: list) -> None:
    """Handle /github subcommands for PRs, issues, and repositories."""
    if command != "/github":
        return

    if not args:
        print_info("Usage: /github prs | /github issues | /github repos")
        return

    action = str(args[0]).strip().lower()
    if action == "prs":
        _print_prs()
        return

    if action == "issues":
        _print_issues()
        return

    if action == "repos":
        _print_repos()
        return

    print_error("Unknown /github command. Use: prs, issues, repos")


def on_message(message: str) -> None:
    """Optional message hook for plugin system broadcast."""
    _ = message
