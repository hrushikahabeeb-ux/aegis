"""Patch validation: syntax per file type, surgical scope, secrets and diff rendering."""

from __future__ import annotations

from app.config import Settings
from app.services.simulator_service import FIXTURES
from app.services.validator_service import (
    PatchValidator,
    build_unified_diff,
    check_dockerfile,
    check_requirements,
    detect_language,
    diff_to_lines,
)

VALIDATOR = PatchValidator(Settings(_env_file=None).protected_paths)

PY = "def add(a, b):\n    return a - b\n\n\ndef sub(a, b):\n    return a - b\n"


def checks(result) -> dict[str, bool]:
    return {c.name: c.ok for c in result.checks}


def test_valid_python_patch() -> None:
    result = VALIDATOR.validate("calc.py", PY, PY.replace("return a - b", "return a + b", 1))
    assert result.ok
    assert checks(result)["python_syntax"]
    assert (result.additions, result.deletions) == (1, 1)


def test_python_syntax_error_is_rejected() -> None:
    result = VALIDATOR.validate("calc.py", PY, PY.replace("return a - b", "return a +", 1))
    assert not result.ok
    detail = next(c.detail for c in result.checks if c.name == "python_syntax")
    assert "SyntaxError line 2" in detail


def test_unchanged_patch_is_rejected() -> None:
    assert not VALIDATOR.validate("calc.py", PY, PY).ok


def test_protected_target_is_rejected() -> None:
    result = VALIDATOR.validate(".env", "A=1\n", "A=2\n")
    assert not result.ok
    assert result.checks[0].name == "path_guard"


def test_large_rewrite_is_not_surgical() -> None:
    original = "\n".join(f"x{i} = {i}" for i in range(100)) + "\n"
    rewritten = "\n".join(f"y{i} = {i}" for i in range(100)) + "\n"
    result = VALIDATOR.validate("big.py", original, rewritten)
    assert not result.ok
    assert not checks(result)["surgical_scope"]


def test_secret_in_added_lines_fails() -> None:
    result = VALIDATOR.validate("calc.py", PY, PY + 'TOKEN = "ghp_' + "x" * 36 + '"\n')
    assert not result.ok
    assert not checks(result)["secrets_scan"]


def test_yaml_and_workflow_checks() -> None:
    validator = PatchValidator([], allow_workflow_patches=True)
    good = "name: CI\non: [push]\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps: []\n"
    assert validator.validate(".github/workflows/ci.yml", good.replace("CI", "C"), good).ok
    broken = validator.validate(".github/workflows/ci.yml", good, good.replace("jobs:", "jobs: [\n"))
    assert not broken.ok
    no_jobs = validator.validate(".github/workflows/ci.yml", good, "name: CI\non: [push]\n")
    assert not checks(no_jobs)["workflow_schema"]
    assert validator.validate("config.yaml", "a: 1\n", "a: 2\n").ok


def test_dockerfile_checks() -> None:
    bad_instruction = check_dockerfile("FROM python:3.12\nRUNN echo hi\n")
    assert not bad_instruction[0].ok and "RUNN" in bad_instruction[0].detail
    no_from = check_dockerfile("RUN echo hi\n")
    assert not no_from[0].ok
    undefined_stage = check_dockerfile("FROM python:3.12 AS runtime\nCOPY --from=builder /app /app\n")
    assert not {c.name: c.ok for c in undefined_stage}["dockerfile_stages"]
    arg_first = check_dockerfile("ARG V=3.12\nFROM python:${V}\nCMD [\"python\"]\n")
    assert arg_first[0].ok


def test_dockerfile_stale_copy_path_is_a_warning_not_a_blocker() -> None:
    before = {c.name: c for c in check_dockerfile(FIXTURES["dockerfile"]["before"])}
    after = {c.name: c for c in check_dockerfile(FIXTURES["dockerfile"]["after"])}
    assert not before["dockerfile_copy_paths"].ok
    assert before["dockerfile_copy_paths"].severity == "warning"
    assert "line 22" in before["dockerfile_copy_paths"].detail
    assert after["dockerfile_copy_paths"].ok


def test_requirements_parsing() -> None:
    assert check_requirements(FIXTURES["missing-dep"]["after"]).ok
    assert check_requirements("fastapi>=0.100,<1\n-r base.txt\nuvicorn[standard]==0.30 ; python_version>'3.9'\n").ok
    assert not check_requirements("fastapi===\n???\n").ok


def test_language_detection() -> None:
    assert detect_language("Dockerfile") == "dockerfile"
    assert detect_language("docker/Dockerfile.prod") == "dockerfile"
    assert detect_language("requirements-dev.txt") == "requirements"
    assert detect_language("src/app.py") == "python"
    assert detect_language(".github/workflows/ci.yml") == "yaml"


def test_diff_lines_match_line_numbers() -> None:
    diff = build_unified_diff("calc.py", PY, PY.replace("return a - b", "return a + b", 1))
    lines, additions, deletions = diff_to_lines(diff)
    assert lines[0].kind == "hunk"
    removed = next(line for line in lines if line.kind == "del")
    added = next(line for line in lines if line.kind == "add")
    assert removed.oldNo == 2 and added.newNo == 2
    assert (additions, deletions) == (1, 1)


def test_all_simulation_fixtures_validate() -> None:
    for scenario_id, fixture in FIXTURES.items():
        result = VALIDATOR.validate(fixture["file"], fixture["before"], fixture["after"])
        assert result.ok, (scenario_id, [c for c in result.checks if not c.ok])
