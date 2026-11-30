"""Tests for GET /holidays: the company holiday list (app/main.py -> attendance_service.list_company_holidays)."""
import pytest
from fastapi.testclient import TestClient

from app import main
from app.core import downtime
from app.hr.attendance import store as attendance_store

client = TestClient(main.app)
HEADERS = {"Authorization": "Bearer any-token"}

HOLIDAY_ROWS = [
    {"holiday_date": "2026-12-25", "name": "Christmas"},
    {"holiday_date": "2027-01-01", "name": "New Year"},
    {"holiday_date": "2027-01-26", "name": "Republic Day"},
]


def make_employee(role="employee", must_change_password=False, has_government_id=True):
    return {"employee_id": 3, "emp_id": "EMP003", "full_name": "Test", "dept": "IT", "role": role,
            "must_change_password": must_change_password, "has_government_id": has_government_id}


@pytest.fixture
def api(monkeypatch):
    class Api:
        employee = make_employee()
        rows = list(HOLIDAY_ROWS)
    holder = Api()
    monkeypatch.setattr(main.auth, "load_employee_from_token", lambda token: holder.employee)
    monkeypatch.setattr(attendance_store, "list_all_holidays", lambda: holder.rows)
    return holder


def test_it_needs_a_login_a_changed_password_and_a_government_id(api):
    assert client.get("/holidays").status_code == 401
    api.employee = make_employee(must_change_password=True)
    response = client.get("/holidays", headers=HEADERS)
    assert response.status_code == 403 and response.json()["code"] == "must_change_password"
    api.employee = make_employee(has_government_id=False)
    response = client.get("/holidays", headers=HEADERS)
    assert response.status_code == 403 and response.json()["code"] == "must_submit_government_id"


def test_any_logged_in_employee_gets_the_whole_list(api):
    for role in ("employee", "pm", "hr", "ceo", "superadmin"):
        api.employee = make_employee(role=role)
        response = client.get("/holidays", headers=HEADERS)
        assert response.status_code == 200, role
        assert response.json() == HOLIDAY_ROWS, role


def test_only_the_date_and_the_name_are_sent_out(api):
    api.rows = [{"holiday_date": "2026-12-25", "name": "Christmas", "created_by": "someone", "internal_note": "not for the website"}]
    assert client.get("/holidays", headers=HEADERS).json() == [{"holiday_date": "2026-12-25", "name": "Christmas"}]


def test_no_holidays_yet_is_an_empty_list_not_an_error(api):
    api.rows = []
    response = client.get("/holidays", headers=HEADERS)
    assert response.status_code == 200 and response.json() == []


def test_the_store_asks_the_database_for_every_row_oldest_first(monkeypatch):
    asked = {}

    def fake_read_rows(table_name, params, action_description):
        asked.update(table=table_name, params=params)
        return HOLIDAY_ROWS

    monkeypatch.setattr(attendance_store, "read_rows", fake_read_rows)
    assert attendance_store.list_all_holidays() == HOLIDAY_ROWS
    assert asked["table"] == "holidays"
    assert asked["params"]["order"] == "holiday_date.asc"
    assert asked["params"]["select"] == "holiday_date,name"
    assert not any(key in asked["params"] for key in ("and", "holiday_date", "limit"))   # no date filter: the whole list


def test_the_holiday_list_is_never_switched_off_by_a_downtime_page():
    # The attendance calendars read it too, so a page marked down for maintenance must not take it away.
    assert downtime.page_key_for_path("/holidays") is None
