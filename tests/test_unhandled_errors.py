"""An error nothing else caught is written, with its traceback, to data/logs/errors.log, and the website
still gets the same plain 500 reply as before. (The tests write into a temporary folder: see conftest.py.)"""
import pytest
from fastapi.testclient import TestClient

from app import main
from app.core import logs, version

# raise_server_exceptions=False: behave like the real server, which answers 500 instead of raising in the caller
client = TestClient(main.app, raise_server_exceptions=False)


def read_error_log():
    path = logs.LOG_DIR / logs.ERROR_LOG
    return path.read_text(encoding="utf-8") if path.exists() else ""


@pytest.fixture
def broken_version(monkeypatch):
    def fail():
        raise RuntimeError("boom in the version lookup")
    monkeypatch.setattr(version, "get_version", fail)


def test_an_unexpected_error_still_answers_with_the_plain_500(broken_version):
    response = client.get("/version")
    assert response.status_code == 500
    assert response.text == "Internal Server Error"
    assert response.headers["content-type"].startswith("text/plain")


def test_an_unexpected_error_is_written_to_errors_log_with_its_traceback(broken_version):
    before = read_error_log()
    client.get("/version")
    added = read_error_log()[len(before):]
    assert "ERROR Unhandled error on GET /version" in added
    assert "Traceback (most recent call last)" in added
    assert "RuntimeError: boom in the version lookup" in added


def test_the_query_string_is_never_written(broken_version):
    before = read_error_log()
    client.get("/version?token=secret-value-123&name=Someone")
    added = read_error_log()[len(before):]
    assert "Unhandled error on GET /version" in added
    assert "secret-value-123" not in added
    assert "Someone" not in added


def test_each_request_gets_its_own_entry(broken_version):
    before = read_error_log()
    client.get("/version")
    client.get("/version")
    assert (read_error_log()[len(before):]).count("Unhandled error on GET /version") == 2


def test_a_handled_error_is_not_written_to_errors_log():
    before = read_error_log()
    response = client.get("/me")                 # no login: the normal 401 JSON reply
    assert response.status_code == 401
    assert read_error_log() == before


def test_a_working_request_writes_nothing_to_errors_log():
    before = read_error_log()
    assert client.get("/version").status_code == 200
    assert read_error_log() == before
