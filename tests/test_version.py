"""Tests for GET /version and app/core/version.py (the commit the running server started from)."""
import re
import shutil
import subprocess

import pytest
from fastapi.testclient import TestClient

from app import main
from app.core import version

client = TestClient(main.app)


def test_version_is_open_and_has_the_three_fields():
    response = client.get("/version")           # no login
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"commit", "committed_at", "started_at"}
    assert re.fullmatch(r"[0-9a-f]{7,40}|unknown", body["commit"])
    assert body["started_at"].endswith("+00:00")


def test_version_is_not_taken_down_by_a_maintenance_setting(monkeypatch):
    monkeypatch.setenv("DOWNTIME_PAGES", "home,chat,documents,leave_and_wfh,payslips,approvals,attendance,me,admin,superadmin,messages")
    assert client.get("/version").status_code == 200


def test_version_does_not_show_a_commit_message_or_a_path():
    assert "message" not in client.get("/version").json()
    assert "/" not in client.get("/version").json()["commit"]


def test_the_answer_is_unknown_when_git_is_not_installed(monkeypatch):
    def no_git(*args, **kwargs):
        raise FileNotFoundError("git")
    monkeypatch.setattr(version.subprocess, "run", no_git)
    assert version.read_git_value(["rev-parse", "HEAD"]) is None
    assert version.read_build() == {"commit": "unknown", "committed_at": None}


def test_the_answer_is_unknown_when_git_fails_or_times_out(monkeypatch):
    failed = subprocess.CompletedProcess(args=["git"], returncode=128, stdout="", stderr="fatal: not a git repository")
    monkeypatch.setattr(version.subprocess, "run", lambda *args, **kwargs: failed)
    assert version.read_build() == {"commit": "unknown", "committed_at": None}

    def too_slow(*args, **kwargs):
        raise subprocess.TimeoutExpired("git", 5)
    monkeypatch.setattr(version.subprocess, "run", too_slow)
    assert version.read_git_value(["log"]) is None


@pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
def test_the_commit_and_date_come_from_the_repository_in_the_folder(tmp_path):
    def git(*arguments):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *arguments], cwd=tmp_path, check=True, capture_output=True)
    git("init", "-q")
    (tmp_path / "file.txt").write_text("one")
    git("add", "file.txt")
    git("commit", "-q", "-m", "first")
    expected = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=tmp_path, capture_output=True, text=True).stdout.strip()
    build = version.read_build(tmp_path)
    assert build["commit"] == expected
    assert re.match(r"\d{4}-\d{2}-\d{2}T", build["committed_at"])


def test_the_started_at_time_does_not_change_between_calls():
    assert client.get("/version").json()["started_at"] == client.get("/version").json()["started_at"]
