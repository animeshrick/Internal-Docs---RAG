"""Tests for write_log (app/core/logs.py): plain files in data/logs that show what happened and what went wrong."""
import logging
import re

import pytest

from app.core import logs
from app.core.logs import write_log


@pytest.fixture
def log_dir(tmp_path, monkeypatch):
    folder = tmp_path / "logs"
    monkeypatch.setattr(logs, "LOG_DIR", folder)
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    yield folder
    logs.close_log_files()


def read(log_dir, name="app.log"):
    return (log_dir / name).read_text(encoding="utf-8")


def test_a_line_has_the_time_the_level_and_the_message(log_dir):
    write_log("app.log", "Holiday Diwali added")
    assert re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d [+-]\d{4} INFO Holiday Diwali added\n", read(log_dir))


def test_the_folder_is_created_when_it_is_missing(log_dir):
    assert not log_dir.exists()
    write_log("app.log", "first")
    assert (log_dir / "app.log").exists()


def test_data_is_added_after_a_bar(log_dir):
    write_log("app.log", "Leave decided", {"id": 7, "decision": "approved"})
    assert "Leave decided | {'id': 7, 'decision': 'approved'}" in read(log_dir)


def test_an_empty_file_name_uses_app_log(log_dir):
    write_log("", "no name given")
    assert "no name given" in read(log_dir, "app.log")


def test_each_file_gets_only_its_own_lines(log_dir):
    write_log("app.log", "to app")
    write_log("errors.log", "to errors", log_level=logging.ERROR)
    assert "to app" in read(log_dir) and "to errors" not in read(log_dir)
    assert "to errors" in read(log_dir, "errors.log") and "to app" not in read(log_dir, "errors.log")


def test_the_level_is_written(log_dir):
    write_log("errors.log", "disk is slow", log_level=logging.WARNING)
    write_log("errors.log", "upload failed", log_level=logging.ERROR)
    text = read(log_dir, "errors.log")
    assert " WARNING disk is slow" in text and " ERROR upload failed" in text


def test_log_level_in_the_environment_is_the_lowest_level_written(log_dir, monkeypatch):
    monkeypatch.setenv("LOG_LEVEL", "warning")
    write_log("quiet.log", "an info line")
    write_log("quiet.log", "a warning line", log_level=logging.WARNING)
    text = read(log_dir, "quiet.log")
    assert "an info line" not in text and "a warning line" in text


def test_an_unknown_log_level_falls_back_to_info(log_dir, monkeypatch):
    monkeypatch.setenv("LOG_LEVEL", "LOUD")
    write_log("app.log", "still written")
    assert "still written" in read(log_dir)


def test_the_traceback_is_written_when_asked_for(log_dir):
    try:
        1 / 0
    except ZeroDivisionError:
        write_log("errors.log", "Chat request failed", log_level=logging.ERROR, exc_info=True)
    text = read(log_dir, "errors.log")
    assert "ERROR Chat request failed" in text
    assert "Traceback (most recent call last)" in text and "ZeroDivisionError" in text


def test_no_traceback_is_written_when_not_asked_for(log_dir):
    write_log("errors.log", "plain", log_level=logging.ERROR)
    assert "Traceback" not in read(log_dir, "errors.log")


def test_percent_signs_in_a_message_are_kept_as_they_are(log_dir):
    write_log("app.log", "100%s done, %d left")
    assert "100%s done, %d left" in read(log_dir)


def test_names_in_any_script_are_written_as_utf8(log_dir):
    write_log("app.log", "Login created for \u0985\u09a8\u09bf\u09ae\u09c7\u09b7 and \u0905\u0928\u093f\u092e\u0947\u0937")
    assert "\u0985\u09a8\u09bf\u09ae\u09c7\u09b7" in read(log_dir)


def test_a_file_name_is_never_a_path(log_dir):
    write_log("../../escape.log", "stays inside the log folder")
    assert (log_dir / "escape.log").exists()
    assert not (log_dir.parent.parent / "escape.log").exists()


def test_a_file_that_cannot_be_written_never_raises_and_the_line_goes_to_stderr(tmp_path, monkeypatch, capsys):
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("a file where the log folder should be")
    monkeypatch.setattr(logs, "LOG_DIR", blocker / "logs")
    write_log("app.log", "Employee EMP-1 created")                     # must not raise
    assert "Employee EMP-1 created" in capsys.readouterr().err


def test_the_file_rotates_instead_of_growing_forever(log_dir, monkeypatch):
    monkeypatch.setattr(logs, "MAXIMUM_LOG_BYTES", 400)
    monkeypatch.setattr(logs, "OLD_LOG_COPIES", 2)
    for number in range(60):
        write_log("rotating.log", f"line number {number} " + "x" * 40)
    names = sorted(path.name for path in log_dir.iterdir())
    assert names == ["rotating.log", "rotating.log.1", "rotating.log.2"]     # three files at most, the oldest lines dropped


def test_the_rotation_limits_are_five_megabytes_and_five_copies():
    assert logs.MAXIMUM_LOG_BYTES == 5 * 1024 * 1024 and logs.OLD_LOG_COPIES == 5


def test_two_threads_starting_a_file_at_once_make_one_handler(log_dir):
    import threading
    threads = [threading.Thread(target=write_log, args=("race.log", f"line {number}")) for number in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    lines = read(log_dir, "race.log").splitlines()
    assert len(lines) == 20 and len(set(lines)) == 20                  # no line twice


def test_a_handler_attached_by_someone_else_does_not_stop_the_file_being_written(log_dir):
    file_logger = logging.getLogger(f"{logs._LOGGER_PREFIX}{log_dir / 'shared.log'}")
    stranger = logging.NullHandler()
    file_logger.addHandler(stranger)
    try:
        write_log("shared.log", "still written")
        assert "still written" in read(log_dir, "shared.log")
    finally:
        file_logger.removeHandler(stranger)


def test_closing_the_log_files_leaves_other_handlers_alone(log_dir):
    file_logger = logging.getLogger(f"{logs._LOGGER_PREFIX}{log_dir / 'other.log'}")
    stranger = logging.NullHandler()
    file_logger.addHandler(stranger)
    try:
        write_log("other.log", "first")
        logs.close_log_files()
        assert file_logger.handlers == [stranger]
    finally:
        file_logger.removeHandler(stranger)
