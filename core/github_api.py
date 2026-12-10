import base64
import os
import requests

from core.config import GITHUB_TOKEN, GITHUB_REPOSITORY, GITHUB_BRANCH

import re
API_ROOT = "https://api.github.com"
TIMEOUT = 20
DEFAULT_REPOSITORY = GITHUB_REPOSITORY
DEFAULT_BRANCH = GITHUB_BRANCH


class GitHubAPIError(RuntimeError):
    """Bezpečná chyba GitHub API bez vypisovania autorizačných údajov."""


def _headers():
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = GITHUB_TOKEN or os.getenv("GITHUB_TOKEN", "")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _request(path, params=None):
    url = f"{API_ROOT}{path}"
    try:
        response = requests.get(
            url, headers=_headers(), params=params, timeout=TIMEOUT
        )
    except requests.RequestException as error:
        raise GitHubAPIError("Sieťové spojenie s GitHubom zlyhalo.") from error

    if response.status_code == 404:
        raise GitHubAPIError(
            "Repozitár alebo cesta neexistuje, prípadne chýba prístupový token."
        )
    if response.status_code in (401, 403):
        raise GitHubAPIError(
            "GitHub odmietol prístup. Skontroluj token a jeho oprávnenia."
        )
    if not response.ok:
        raise GitHubAPIError(f"GitHub vrátil HTTP {response.status_code}.")
    try:
        return response.json()
    except ValueError as error:
        raise GitHubAPIError("GitHub vrátil neplatnú JSON odpoveď.") from error


def _repository(repository=None):
    value = repository or DEFAULT_REPOSITORY
    if not value or value.count("/") != 1:
        raise ValueError("Repozitár musí mať formát vlastník/názov.")
    owner, name = value.split("/", 1)
    if not owner or not name or ".." in value:
        raise ValueError("Neplatný názov repozitára.")
    return owner, name


def _branch(branch=None):
    value = branch or DEFAULT_BRANCH
    if not value or value.startswith("-") or ".." in value:
        raise ValueError("Neplatný názov vetvy.")
    return value


def _repo_path(repository=None):
    owner, name = _repository(repository)
    return f"/repos/{owner}/{name}"


def get_repository_status(repository=None, branch=None):
    base = _repo_path(repository)
    branch_name = _branch(branch)
    repo_data = _request(base)
    branch_data = _request(f"{base}/branches/{branch_name}")
    commit = branch_data.get("commit", {})
    commit_data = commit.get("commit", {})
    return {
        "full_name": repo_data.get("full_name", repository or DEFAULT_REPOSITORY),
        "visibility": "private" if repo_data.get("private") else "public",
        "html_url": repo_data.get("html_url", ""),
        "branch": branch_name,
        "commit_sha": commit.get("sha", ""),
        "commit_message": commit_data.get("message", "").splitlines()[0],
    }


def list_repository_files(repository=None, path="", branch=None):
    if not isinstance(path, str) or path.startswith("/") or ".." in path.split("/"):
        raise ValueError("Neplatná cesta v repozitári.")
    base = _repo_path(repository)
    endpoint = f"{base}/contents"
    if path:
        endpoint += "/" + path.strip("/")
    data = _request(endpoint, params={"ref": _branch(branch)})
    if isinstance(data, dict):
        data = [data]
    return [
        {
            "name": item.get("name", ""),
            "path": item.get("path", ""),
            "type": item.get("type", ""),
            "size": item.get("size", 0),
        }
        for item in data
        if item.get("type") in ("file", "dir")
    ]


def get_recent_commits(repository=None, branch=None, limit=7):
    limit = max(1, min(int(limit), 20))
    data = _request(
        f"{_repo_path(repository)}/commits",
        params={"sha": _branch(branch), "per_page": limit},
    )
    return [
        {
            "sha": item.get("sha", ""),
            "message": item.get("commit", {}).get("message", "").splitlines()[0],
            "date": (
                item.get("commit", {}).get("author", {}).get("date", "")
            ),
        }
        for item in data
    ]



def _select_analysis_paths(available):
    base_files = {
        "bot.py",
        "core/config.py",
        "core/gemini.py",
        "core/github_api.py",
        "core/memory.py",
        "core/facts.py",
        "core/tools.py",
        "core/agent.py",
        "core/calendar.py",
    }
    selected = base_files.intersection(available)

    selected.update(
        path for path in available
        if path.startswith("tests/")
        and path.endswith(".py")
        and not any(part.startswith(".") for part in path.split("/"))
    )
    return sorted(selected)


def _redact_sensitive_content(content):
    assignment_pattern = (
        r'(?im)^(?P<prefix>\s*(?:export\s+)?'
        r'[A-Za-z_][A-Za-z0-9_]*'
        r'(?:TOKEN|SECRET|PASSWORD|PASSWD|API_KEY|PRIVATE_KEY|'
        r'CREDENTIAL|AUTHORIZATION)[A-Za-z0-9_]*\s*[:=]\s*)'
        r'(?P<quote>["\'])(?P<value>.*?)(?P=quote)'
        r'(?P<suffix>\s*(?:#.*)?)$'
    )

    content = re.sub(
        assignment_pattern,
        lambda match: (
            match.group("prefix")
            + match.group("quote")
            + "[REDACTED]"
            + match.group("quote")
            + match.group("suffix")
        ),
        content,
    )

    secret_patterns = [
        r'\bgithub_pat_[A-Za-z0-9_]{20,}\b',
        r'\bgh[pousr]_[A-Za-z0-9]{20,}\b',
        r'\bAIza[0-9A-Za-z_-]{20,}\b',
        r'\b\d{6,}:[A-Za-z0-9_-]{20,}\b',
        r'\bsk-[A-Za-z0-9_-]{20,}\b',
    ]

    for pattern in secret_patterns:
        content = re.sub(pattern, "[REDACTED]", content)

    content = re.sub(
        r'(?i)(Bearer\s+)[A-Za-z0-9._~+/-]{20,}',
        r'\1[REDACTED]',
        content,
    )

    return content


def get_analysis_context(repository=None, branch=None):
    base = _repo_path(repository)
    branch_name = _branch(branch)
    branch_data = _request(f"{base}/branches/{branch_name}")
    tree_sha = (
        branch_data.get("commit", {})
        .get("commit", {})
        .get("tree", {})
        .get("sha")
    )
    if not tree_sha:
        raise GitHubAPIError("Nepodarilo sa získať SHA stromu repozitára.")

    tree = _request(
        f"{base}/git/trees/{tree_sha}", params={"recursive": "1"}
    )
    if tree.get("truncated"):
        raise GitHubAPIError("GitHub skrátil strom; analýza by nebola úplná.")

    available = {
        item.get("path") for item in tree.get("tree", [])
        if item.get("type") == "blob"
    }
    selected = _select_analysis_paths(available)

    sections = [
        f"REPOZITÁR: {repository or DEFAULT_REPOSITORY}\n"
        f"VETVA: {branch_name}"
    ]

    for path in selected:
        file_data = _request(
            f"{base}/contents/{path}", params={"ref": branch_name}
        )
        content = file_data.get("content", "")

        if file_data.get("encoding") == "base64":
            try:
                content = base64.b64decode(content).decode(
                    "utf-8", errors="replace"
                )
            except (ValueError, TypeError):
                content = "[Obsah súboru sa nepodarilo dekódovať.]"

        content = _redact_sensitive_content(content)
        sections.append(f"\n--- {path} ---\n{content[:6500]}")

    return "\n".join(sections)[:20000]
