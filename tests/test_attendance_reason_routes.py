"""Tests for the optional {"reason"} body of POST /attendance/check-in and /attendance/check-out (app/main.py).
The rules about WHEN a reason is kept are in test_attendance.py; here only the web side is checked."""
import pytest
from fastapi.testclient import TestClient

from app import main
from app.api.limits import MAXIMUM_ATTENDANCE_REASON_LENGTH
from app.hr.attendance import service as attendance_service

client = TestClient(main.app)
HEADERS = {"Authorization": "Bearer any-token"}

TODAY_STATE = {"work_date": "2026-11-12", "status": "checked_in", "is_late": True, "is_early_leave": False,
               "check_in_reason": "Traffic", "can_check_in": False, "can_check_out": True,
               "office_start": "10:00", "office_end": "19:00", "late_after": "10:45", "network_check_enabled": False}


@pytest.fixture
def calls(monkeypatch):
    seen = []
    employee = {"employee_id": 3, "emp_id": "EMP003", "full_name": "Test", "dept": "IT", "role": "employee",
                "must_change_password": False, "has_government_id": True}
    monkeypatch.setattr(main.auth, "load_employee_from_token", lambda token: employee)
    monkeypatch.setattr(attendance_service, "check_in", lambda who, ip, reason=None, device=None: seen.append(("in", reason)) or TODAY_STATE)
    monkeypatch.setattr(attendance_service, "check_out", lambda who, ip, reason=None, device=None: seen.append(("out", reason)) or TODAY_STATE)
    return seen


@pytest.mark.parametrize("path, action", [("/attendance/check-in", "in"), ("/attendance/check-out", "out")])
def test_a_check_in_or_out_without_a_body_still_works(calls, path, action):
    assert client.post(path, headers=HEADERS).status_code == 200
    assert calls == [(action, None)]


@pytest.mark.parametrize("path, action", [("/attendance/check-in", "in"), ("/attendance/check-out", "out")])
def test_the_reason_reaches_the_service(calls, path, action):
    response = client.post(path, json={"reason": "Traffic"}, headers=HEADERS)
    assert response.status_code == 200 and response.json()["check_in_reason"] == "Traffic"
    assert calls == [(action, "Traffic")]


def test_a_null_or_missing_reason_is_fine(calls):
    assert client.post("/attendance/check-in", json={"reason": None}, headers=HEADERS).status_code == 200
    assert client.post("/attendance/check-out", json={}, headers=HEADERS).status_code == 200
    assert calls == [("in", None), ("out", None)]


@pytest.mark.parametrize("path", ["/attendance/check-in", "/attendance/check-out"])
def test_a_reason_that_is_too_long_is_refused_before_anything_runs(calls, path):
    response = client.post(path, json={"reason": "x" * (MAXIMUM_ATTENDANCE_REASON_LENGTH + 1)}, headers=HEADERS)
    assert response.status_code == 422 and calls == []
    assert client.post(path, json={"reason": "x" * MAXIMUM_ATTENDANCE_REASON_LENGTH}, headers=HEADERS).status_code == 200


def test_both_still_need_a_login(calls):
    assert client.post("/attendance/check-in", json={"reason": "Traffic"}).status_code == 401
    assert client.post("/attendance/check-out").status_code == 401
    assert calls == []
