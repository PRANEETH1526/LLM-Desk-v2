"""Create a local bare git repo for the offline demo and print the env to use.

Usage:
    python -m harness.demo_setup

Creates a seeded bare repository under a temp dir and prints the exact
environment + uvicorn command to start the backend in fully-offline demo mode
(no LLM key, no E2B, no GitHub, no S3). Then run `python -m harness.cli`.
"""

from __future__ import annotations

import os
import subprocess
import tempfile


def _run(*args, cwd):
    subprocess.run(args, cwd=cwd, check=True, capture_output=True)


def main() -> None:
    base = tempfile.mkdtemp(prefix="agent-demo-")
    work = os.path.join(base, "seed")
    os.makedirs(work)

    _run("git", "init", "-q", cwd=work)
    _run("git", "config", "user.email", "seed@example.com", cwd=work)
    _run("git", "config", "user.name", "Seed", cwd=work)
    with open(os.path.join(work, "README.md"), "w", encoding="utf-8") as f:
        f.write("# demo repo\n\nA tiny repo for the coding-agent demo.\n")
    with open(os.path.join(work, "app.py"), "w", encoding="utf-8") as f:
        f.write("def add(a, b):\n    return a + b\n")
    _run("git", "add", "-A", cwd=work)
    _run("git", "commit", "-q", "-m", "initial", cwd=work)
    _run("git", "branch", "-M", "main", cwd=work)

    bare = os.path.join(base, "remote.git")
    _run("git", "clone", "-q", "--bare", work, bare, cwd=base)
    # Allow pushes into the checked-out branch of this bare repo.
    _run("git", "config", "receive.denyCurrentBranch", "ignore", cwd=bare)

    bare_url = "file://" + bare.replace("\\", "/")

    print("\n=== Offline demo is ready ===\n")
    print("1) Start the backend in demo mode (new terminal), from the backend/ dir:\n")
    print("   ENVIRONMENT=development \\")
    print("   MODEL_ROUTER=mock \\")
    print("   SANDBOX_PROVIDER=local \\")
    print("   STORAGE_PROVIDER=local \\")
    print(f"   DEMO_REPO_URL='{bare_url}' \\")
    print("   uvicorn app.main:app --port 8000\n")
    print("   (PowerShell: set each with $env:NAME='...' on its own line, then run uvicorn.)\n")
    print("2) In another terminal, run the harness:\n")
    print("   python -m harness.cli\n")
    print("Demo repo (bare remote):", bare_url)


if __name__ == "__main__":
    main()
