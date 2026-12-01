"""load_env: tiny helper that reads a .env file into os.environ.

Usage in any script:
    from load_env import load_env
    load_env()
    key = os.environ["MY_API_KEY"]

Standard library only. Never prints values.
"""

import os
from pathlib import Path

# Default .env location: next to this file
DEFAULT_PATH = Path(__file__).resolve().parent / ".env"


def read_env(path=DEFAULT_PATH):
    """Parse a .env file into a dict, skipping blank lines and # comments."""
    values = {}
    path = Path(path)
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        value = value.strip()
        # Remove matching surrounding quotes, e.g. KEY="abc"
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[name.strip()] = value
    return values


def load_env(path=DEFAULT_PATH, override=False):
    """Copy .env values into os.environ. Existing variables win unless override=True.

    Returns the list of variable NAMES that were loaded (never the values).
    """
    loaded = []
    for name, value in read_env(path).items():
        if override or name not in os.environ:
            os.environ[name] = value
            loaded.append(name)
    return loaded
