"""Automated repository compliance verification script."""

from __future__ import annotations

from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent

REQUIRED_PATHS = [
    "README.md",
    "SUBMISSION.md",
    "Dockerfile",
    "pyproject.toml",
    "uv.lock",
    "Makefile",
    "src/bond_engine/__init__.py",
    "src/bond_engine/cli.py",
    "tests/test_calendar.py",
    "tests/test_daycount.py",
    "tests/test_schedule.py",
    "tests/test_pricing_golden.py",
    "tests/test_risk_elasticity.py",
    "tests/test_invariants_property.py",
    "tests/test_adversarial.py",
    "tests/test_batch_concurrency.py",
    "tests/test_cli_integration.py",
    "src/bond_engine/samples/single_us_treasury.json",
    "src/bond_engine/samples/batch_mixed_conventions.json",
    "src/bond_engine/samples/batch_with_malformed.json",
    "tests/benchmark.py",
    "tests/verify_compliance.py",
]

REQUIRED_SUBMISSION_SECTIONS = [
    "Submission Header:",
    "Candidate Name:",
    "Institution & Roll Identifier:",
    "GitHub Repository Link:",
    "Target Commit Hash:",
    "1. Problem Definition",
    "2. Solution Approach with usecase",
    "3. User Interface Design",
    "4. System Architecture & Technical Approach",
    "5. Invariants, Concurrency & Edge Conditions",
    "6. Empirical Benchmarks & Performance Metrics",
    "7. Trade-Off Analysis & Scalability Limits",
    "8. AI Assistance Audit Log",
]

FORBIDDEN_PLACEHOLDERS = [
    "TODO",
    "TBD",
    "FIXME",
    "lorem ipsum",
    "sha256:0000",
    "PLACEHOLDER",
]


ALLOWED_ROOT_ENTRIES = {
    ".git",
    ".gitignore",
    "Dockerfile",
    "Makefile",
    "README.md",
    "SUBMISSION.md",
    "pyproject.toml",
    "src",
    "tests",
    "uv.lock",
}


def main() -> int:
    errors: list[str] = []

    for entry in ROOT.iterdir():
        if entry.name not in ALLOWED_ROOT_ENTRIES:
            errors.append(f"Unexpected root entry outside challenge layout: {entry.name}")

    for rel in REQUIRED_PATHS:
        if not (ROOT / rel).exists():
            errors.append(f"Missing required deliverable: {rel}")

    sub_path = ROOT / "SUBMISSION.md"
    if sub_path.is_file():
        sub_text = sub_path.read_text(encoding="utf-8")
        words = re.findall(r"\S+", sub_text)
        word_count = len(words)
        print(f"SUBMISSION.md word count: {word_count} / 800")
        if word_count > 800:
            errors.append(f"SUBMISSION.md exceeds 800-word limit ({word_count} words).")
        for heading in REQUIRED_SUBMISSION_SECTIONS:
            if heading not in sub_text:
                errors.append(f"SUBMISSION.md missing required section/header: {heading}")
        if re.search(r"\[(?:Full Name|College Name|URL|Exact .*?SHA)\]", sub_text):
            print("WARNING: SUBMISSION.md still contains bracketed candidate metadata placeholders to fill before final push.")
    else:
        word_count = 0

    # Check code/docs for placeholder strings
    scan_files = [
        ROOT / "README.md",
        ROOT / "Dockerfile",
        ROOT / "Makefile",
        *(ROOT / "src" / "bond_engine").glob("*.py"),
        *(ROOT / "tests").glob("*.py"),
    ]
    for fpath in scan_files:
        content = fpath.read_text(encoding="utf-8")
        for token in FORBIDDEN_PLACEHOLDERS:
            if token in content and fpath.name != "verify_compliance.py":
                errors.append(f"Forbidden placeholder '{token}' found in {fpath.relative_to(ROOT)}")

    # Verify unittest suite passes
    test_proc = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
        cwd=str(ROOT),
        env={"PYTHONPATH": str(ROOT / "src"), "PATH": "/usr/bin:/bin:/usr/local/bin"},
        capture_output=True,
        text=True,
        check=False,
    )
    if test_proc.returncode != 0:
        errors.append(f"Test suite failed:\n{test_proc.stdout}\n{test_proc.stderr}")
    else:
        print("Unit/integration/invariant test suite: PASSED")

    # Verify Makefile sample run target works end-to-end
    make_proc = subprocess.run(
        ["make", "run"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    if make_proc.returncode != 0:
        errors.append(f"`make run` failed:\n{make_proc.stdout}\n{make_proc.stderr}")
    else:
        print("`make run` sample evaluation: PASSED")

    if errors:
        print("\nCOMPLIANCE AUDIT FAILED:")
        for e in errors:
            print(f" - {e}")
        return 1

    print("\nCOMPLIANCE AUDIT PASSED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
