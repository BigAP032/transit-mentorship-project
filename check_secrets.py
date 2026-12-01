"""check_secrets: fails (exit code 1) if secrets could end up in git.

Checks:
  1. .env (or any .env.* except .env.example) is tracked or staged by git.
  2. Any file git would commit contains a value from .env.
  3. Anything in the brain/ vault (private notes) is tracked, staged or about
     to be committed.

Prints file names and variable NAMES only, never the secret values.
"""

import subprocess
import sys
from pathlib import Path

from load_env import read_env

ROOT = Path(__file__).resolve().parent
MIN_SECRET_LENGTH = 6  # ignore tiny values like "1" to avoid false alarms
# .env settings that are not secret, so their values may appear in files.
# POSTGRES_HOST is 127.0.0.1 (this PC), which is also in the README and docs.
NOT_SECRET = {"POSTGRES_HOST"}


def git_files(*args):
    """Run git ls-files with the given options and return the file list."""
    result = subprocess.run(
        ["git", "ls-files", "-z", *args],
        cwd=ROOT, capture_output=True, check=True,
    )
    return [f for f in result.stdout.decode("utf-8").split("\0") if f]


def is_env_file(name):
    """True for .env and .env.* files, except the .env.example template."""
    base = Path(name).name
    return (base == ".env" or base.startswith(".env.")) and base != ".env.example"


def is_brain_file(name):
    """True for anything inside the brain/ vault folder."""
    return name.startswith("brain/")


def main():
    problems = []

    # 1. Env files must never be tracked/staged
    tracked = git_files("--cached")
    for name in tracked:
        if is_env_file(name):
            problems.append(f"{name} is tracked by git (run: git rm --cached {name})")

    # 2. Scan every file git would commit: tracked/staged + new files not ignored
    secrets = {
        name: value
        for name, value in read_env(ROOT / ".env").items()
        if len(value) >= MIN_SECRET_LENGTH and name not in NOT_SECRET
    }
    commit_candidates = sorted(set(tracked) | set(git_files("--others", "--exclude-standard")))
    for name in commit_candidates:
        path = ROOT / name
        if is_env_file(name) or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for var_name, value in secrets.items():
            if value in text:
                problems.append(f"{name} contains the value of {var_name}")

    # 3. The brain vault must never be tracked or about to be committed
    for name in commit_candidates:
        if is_brain_file(name):
            problems.append(
                f"{name} is in the brain vault and could be committed "
                f"(check brain/.gitignore; if already tracked run: git rm --cached \"{name}\")"
            )

    # Report
    if problems:
        print("FAIL: possible secret or brain leak")
        for p in problems:
            print("  - " + p)
        return 1
    print(f"PASS: scanned {len(commit_candidates)} file(s) against {len(secrets)} secret(s) from .env")
    return 0


if __name__ == "__main__":
    sys.exit(main())
