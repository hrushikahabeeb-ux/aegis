"""GitHub REST integration.

PyGithub is synchronous, so every call runs in ``asyncio.to_thread`` and never
blocks the event loop. Log downloads (which redirect to signed blob URLs) use
``httpx.AsyncClient``. Every request sends ``X-GitHub-Api-Version``.
"""

from __future__ import annotations

import asyncio
import base64
import io
import logging
import zipfile
from dataclasses import dataclass
from functools import partial
from typing import Any, Callable, TypeVar

import httpx
from github import Auth, Github, GithubException
from github.Repository import Repository

from app.config import Settings
from app.security import normalize_repo_path

logger = logging.getLogger(__name__)
R = TypeVar("R")

#: Job-name keywords -> dashboard stage id. First match wins.
STAGE_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("docker", ("docker", "image", "container", "buildx")),
    ("deploy", ("deploy", "release", "publish", "rollout", "k8s", "helm")),
    ("test", ("test", "pytest", "unit", "spec", "e2e", "integration")),
    ("build", ("build", "install", "compile", "lint", "setup", "deps", "package")),
    ("commit", ("checkout", "commit", "prepare")),
]


def stage_for_job(name: str) -> str:
    lowered = name.lower()
    for stage_id, keywords in STAGE_KEYWORDS:
        if any(k in lowered for k in keywords):
            return stage_id
    return "build"


class GitHubError(RuntimeError):
    pass


@dataclass(slots=True)
class JobInfo:
    id: int
    name: str
    status: str
    conclusion: str | None
    stage_id: str
    duration_ms: int | None
    html_url: str | None
    failed_steps: list[str]


class GitHubService:
    def __init__(self, settings: Settings) -> None:
        if not settings.github_token:
            raise GitHubError("GITHUB_TOKEN is not configured")
        self.settings = settings
        self._gh = Github(
            auth=Auth.Token(settings.github_token),
            base_url=settings.github_api_url,
            api_version=settings.github_api_version,
            timeout=20,
            per_page=100,
        )
        self._repos: dict[str, Repository] = {}
        self._http = httpx.AsyncClient(
            base_url=settings.github_api_url,
            headers={
                "Authorization": f"Bearer {settings.github_token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": settings.github_api_version,
                "User-Agent": "AegisCI",
            },
            timeout=httpx.Timeout(30.0, connect=10.0),
            follow_redirects=True,
        )

    async def close(self) -> None:
        await self._http.aclose()
        await asyncio.to_thread(self._gh.close)

    # ----------------------------------------------------------- utilities
    @staticmethod
    async def _call(fn: Callable[..., R], *args: Any, **kwargs: Any) -> R:
        try:
            return await asyncio.to_thread(partial(fn, *args, **kwargs))
        except GithubException as exc:
            message = exc.data.get("message") if isinstance(exc.data, dict) else str(exc.data)
            raise GitHubError(f"GitHub API {exc.status}: {message}") from exc

    async def repo(self, full_name: str) -> Repository:
        if full_name not in self._repos:
            self._repos[full_name] = await self._call(self._gh.get_repo, full_name)
        return self._repos[full_name]

    async def ping(self) -> dict[str, Any]:
        user = await self._call(self._gh.get_user)
        login = await asyncio.to_thread(lambda: user.login)
        return {"login": login}

    # ------------------------------------------------------ workflow runs
    async def list_jobs(self, full_name: str, run_id: int) -> list[JobInfo]:
        repo = await self.repo(full_name)

        def _jobs() -> list[JobInfo]:
            run = repo.get_workflow_run(run_id)
            out: list[JobInfo] = []
            for job in run.jobs():
                duration = None
                if job.started_at and job.completed_at:
                    duration = int((job.completed_at - job.started_at).total_seconds() * 1000)
                failed_steps = [s.name for s in (job.steps or []) if s.conclusion == "failure"]
                out.append(
                    JobInfo(
                        id=job.id,
                        name=job.name,
                        status=job.status,
                        conclusion=job.conclusion,
                        stage_id=stage_for_job(job.name),
                        duration_ms=duration,
                        html_url=job.html_url,
                        failed_steps=failed_steps,
                    )
                )
            return out

        return await self._call(_jobs)

    async def get_job_logs(self, full_name: str, job_id: int) -> str:
        """Plain-text log of one completed job (follows the 302 to the signed blob URL)."""
        response = await self._http.get(f"/repos/{full_name}/actions/jobs/{job_id}/logs")
        if response.status_code == 404:
            raise GitHubError("job logs not available yet (404)")
        response.raise_for_status()
        return response.text

    async def download_run_logs_archive(self, full_name: str, run_id: int) -> dict[str, str]:
        """Fallback: the zip archive of every job log in the run, as ``{filename: text}``."""
        response = await self._http.get(f"/repos/{full_name}/actions/runs/{run_id}/logs")
        response.raise_for_status()
        out: dict[str, str] = {}
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            for info in archive.infolist():
                if info.is_dir() or info.file_size > 5_000_000:
                    continue
                out[info.filename] = archive.read(info).decode("utf-8", errors="replace")
        return out

    async def get_run_info(self, full_name: str, run_id: int) -> dict[str, Any]:
        repo = await self.repo(full_name)

        def _info() -> dict[str, Any]:
            run = repo.get_workflow_run(run_id)
            return {
                "id": run.id,
                "status": run.status,
                "conclusion": run.conclusion,
                "head_sha": run.head_sha,
                "head_branch": run.head_branch,
                "html_url": run.html_url,
            }

        return await self._call(_info)

    async def find_runs_for_sha(self, full_name: str, sha: str) -> list[dict[str, Any]]:
        repo = await self.repo(full_name)

        def _runs() -> list[dict[str, Any]]:
            runs = repo.get_workflow_runs(head_sha=sha)
            return [
                {"id": r.id, "status": r.status, "conclusion": r.conclusion, "html_url": r.html_url, "name": r.name}
                for r in list(runs[:20])
            ]

        return await self._call(_runs)

    # --------------------------------------------------------- repository
    async def parent_sha(self, full_name: str, sha: str) -> str | None:
        repo = await self.repo(full_name)

        def _parent() -> str | None:
            commit = repo.get_commit(sha)
            return commit.parents[0].sha if commit.parents else None

        return await self._call(_parent)

    async def compare(self, full_name: str, base: str, head: str) -> list[dict[str, Any]]:
        repo = await self.repo(full_name)

        def _compare() -> list[dict[str, Any]]:
            comparison = repo.compare(base, head)
            return [
                {
                    "filename": f.filename,
                    "status": f.status,
                    "additions": f.additions,
                    "deletions": f.deletions,
                    "patch": (f.patch or "")[:4000],
                }
                for f in list(comparison.files)[:50]
            ]

        return await self._call(_compare)

    async def get_file(self, full_name: str, path: str, ref: str) -> tuple[str, str]:
        """Return ``(text, blob_sha)`` of a file at ``ref``."""
        safe = normalize_repo_path(path)
        repo = await self.repo(full_name)

        def _get() -> tuple[str, str]:
            content = repo.get_contents(safe, ref=ref)
            if isinstance(content, list):
                raise GitHubError(f"{safe} is a directory")
            if content.size and content.size > self.settings.max_file_bytes:
                raise GitHubError(f"{safe} is too large ({content.size} bytes)")
            raw = base64.b64decode(content.content) if content.encoding == "base64" else content.decoded_content
            return raw.decode("utf-8"), content.sha

        return await self._call(_get)

    async def file_exists(self, full_name: str, path: str, ref: str) -> bool:
        try:
            await self.get_file(full_name, path, ref)
            return True
        except (GitHubError, UnicodeDecodeError):
            return False

    async def create_branch(self, full_name: str, branch: str, from_sha: str) -> None:
        repo = await self.repo(full_name)
        try:
            await self._call(repo.create_git_ref, f"refs/heads/{branch}", from_sha)
        except GitHubError as exc:
            if "Reference already exists" not in str(exc):
                raise

    async def commit_file(self, full_name: str, branch: str, path: str, content: str, message: str) -> str:
        safe = normalize_repo_path(path)
        repo = await self.repo(full_name)

        def _commit() -> str:
            current = repo.get_contents(safe, ref=branch)
            if isinstance(current, list):
                raise GitHubError(f"{safe} is a directory")
            result = repo.update_file(safe, message, content, current.sha, branch=branch)
            return result["commit"].sha

        return await self._call(_commit)

    async def open_pull_request(self, full_name: str, head: str, base: str, title: str, body: str) -> dict[str, Any]:
        repo = await self.repo(full_name)

        def _open() -> dict[str, Any]:
            pr = repo.create_pull(base=base, head=head, title=title, body=body, maintainer_can_modify=True)
            return {"number": pr.number, "url": pr.html_url}

        return await self._call(_open)

    async def merge_pull_request(self, full_name: str, number: int, method: str, title: str) -> str:
        repo = await self.repo(full_name)

        def _merge() -> str:
            pr = repo.get_pull(number)
            status = pr.merge(commit_title=title, merge_method=method, delete_branch=True)
            if not status.merged:
                raise GitHubError(f"merge refused: {status.message}")
            return status.sha

        return await self._call(_merge)

    async def comment(self, full_name: str, number: int, body: str) -> None:
        repo = await self.repo(full_name)

        def _comment() -> None:
            repo.get_issue(number).create_comment(body)

        await self._call(_comment)

    async def create_issue(self, full_name: str, title: str, body: str, labels: list[str] | None = None) -> dict[str, Any]:
        repo = await self.repo(full_name)

        def _issue() -> dict[str, Any]:
            issue = repo.create_issue(title=title, body=body, labels=labels or [])
            return {"number": issue.number, "url": issue.html_url}

        return await self._call(_issue)
