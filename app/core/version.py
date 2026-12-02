"""
core/version.py - which build of the code is running.

The commit is read once, when the server starts, from the git repository the code lives in (the copy on
the server is a git checkout, see deploy/deploy.sh). It is the commit the running process started from, not
the newest commit on disk, so after a pull and a restart GET /version proves that the restart picked the new
code up. Without git, or outside a repository, the answer is "unknown" and nothing fails.
"""
import datetime
import subprocess

from app.core.paths import PROJECT_ROOT

UNKNOWN = "unknown"


def read_git_value(arguments, folder=PROJECT_ROOT):
    """The text git prints for these arguments in this folder, or None when git is missing or the command fails."""
    try:
        result = subprocess.run(["git", *arguments], cwd=folder, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    text = result.stdout.strip()
    return text if result.returncode == 0 and text else None


def read_build(folder=PROJECT_ROOT):
    """The short commit id and the commit date (ISO 8601) of the code in this folder."""
    return {"commit": read_git_value(["rev-parse", "--short", "HEAD"], folder) or UNKNOWN,
            "committed_at": read_git_value(["log", "-1", "--format=%cI"], folder)}


BUILD = read_build()
STARTED_AT = datetime.datetime.now(datetime.timezone.utc).isoformat()


def get_version():
    """What GET /version returns. Nothing secret: no commit message, no server path."""
    return {**BUILD, "started_at": STARTED_AT}
