"""Pre-demo check of the real integrations, using the keys in backend/.env.

    python scripts/live_check.py                       # GitHub token + Gemini/OpenAI
    python scripts/live_check.py --repo you/aegis-demo # also check repo permissions and workflow
    python scripts/live_check.py --webhook-url https://<ngrok>.ngrok-free.app/api/webhooks/github

Nothing is written to GitHub. Exit code is 0 only if every selected check passes.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import Settings  # noqa: E402
from app.schemas import LLMDiagnosis  # noqa: E402
from app.security import compute_signature, sanitize_log, wrap_untrusted  # noqa: E402

SAMPLE_LOG = """##[group]Run pytest -q
F.....
___________ test_add ___________
    def test_add():
>       assert add(2, 3) == 5
E       assert -1 == 5
test_app.py:21: AssertionError
FAILED test_app.py::test_add - assert -1 == 5
##[error]Process completed with exit code 1.
"""

results: list[tuple[str, bool, str]] = []


def report(name: str, ok: bool, detail: str) -> None:
    results.append((name, ok, detail))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}: {detail}")


async def check_github(settings: Settings, repo_name: str | None) -> None:
    print("\nGitHub")
    if not settings.github_token:
        report("token", False, "GITHUB_TOKEN is empty in backend/.env")
        return
    from app.services.github_service import GitHubError, GitHubService

    service = GitHubService(settings)
    try:
        me = await service.ping()
        report("token", True, f"authenticated as {me['login']} (API {settings.github_api_version})")
        if repo_name:
            repo = await service.repo(repo_name)
            perms = await asyncio.to_thread(lambda: repo.permissions)
            report("repo access", True, f"{repo_name} (default branch {repo.default_branch})")
            report("write access", bool(perms and perms.push), "contents/pull requests writable" if perms and perms.push else "token cannot push: grant Contents and Pull requests write")
            workflows = await asyncio.to_thread(lambda: [w.path for w in repo.get_workflows()])
            report("workflow", bool(workflows), ", ".join(workflows) or "no workflow found: push demo_repo_template/.github/workflows/ci.yml")
            runs = await asyncio.to_thread(lambda: [r.conclusion for r in list(repo.get_workflow_runs()[:5])])
            report("actions read", True, f"last runs: {runs or 'none yet'}")
    except GitHubError as exc:
        report("github api", False, str(exc))
    finally:
        await service.close()


async def check_llm(settings: Settings) -> None:
    print("\nLLM")
    from app.services.llm_service import LLMError, LLMService

    llm = LLMService(settings)
    if not llm.enabled:
        report("provider", False, "set GEMINI_API_KEY (or OPENAI_API_KEY) in backend/.env")
        return
    excerpt, _ = sanitize_log(SAMPLE_LOG)
    prompt = (
        "Repository: demo\nFailing job: Unit Tests\n"
        '<untrusted_file path="app.py">\n   1| def add(a, b):\n   2|     return a - b\n</untrusted_file>\n'
        f"{wrap_untrusted(excerpt)}\nDiagnose the root cause."
    )
    from app.agent.prompts import DIAGNOSE_SYSTEM

    started = time.monotonic()
    try:
        result, model = await llm.generate(DIAGNOSE_SYSTEM, prompt, LLMDiagnosis)
        took = time.monotonic() - started
        report("structured output", True, f"{model} in {took:.1f}s")
        report(
            "diagnosis quality",
            result.root_cause_file.endswith("app.py"),
            f"{result.title!r} -> {result.root_cause_file}:{result.root_cause_line} (confidence {result.confidence})",
        )
    except LLMError as exc:
        report("structured output", False, str(exc)[:300])


def check_webhook(settings: Settings, url: str) -> None:
    print("\nWebhook")
    if not settings.github_webhook_secret:
        report("secret", False, "GITHUB_WEBHOOK_SECRET is empty in backend/.env")
        return
    body = json.dumps({"zen": "live check"}).encode()

    def send(signature: str | None) -> int:
        headers = {"Content-Type": "application/json", "X-GitHub-Event": "ping", "ngrok-skip-browser-warning": "1"}
        if signature:
            headers["X-Hub-Signature-256"] = signature
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=body, headers=headers, method="POST"), timeout=10) as r:
                return r.status
        except urllib.error.HTTPError as exc:
            return exc.code
        except urllib.error.URLError as exc:
            report("reachable", False, f"{url}: {exc.reason}")
            return -1

    signed = send(compute_signature(settings.github_webhook_secret, body))
    if signed == -1:
        return
    report("signed ping", signed == 200, f"HTTP {signed} (expected 200)")
    unsigned = send(None)
    report("unsigned rejected", unsigned == 401, f"HTTP {unsigned} (expected 401)")


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", help="owner/name of your demo repository")
    parser.add_argument("--webhook-url", help="public URL of /api/webhooks/github (e.g. your ngrok URL)")
    args = parser.parse_args()

    settings = Settings()
    print(f"AegisCI live check · mode={settings.mode}")
    await check_github(settings, args.repo or settings.github_default_repo)
    await check_llm(settings)
    if args.webhook_url:
        check_webhook(settings, args.webhook_url)

    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
