"""Tests for work from home: the rules (app/hr/wfh/service.py) and the /wfh endpoints in app/main.py.
Work from home is not leave: its own requests, no balance. The database is the in-memory FakeDatabase."""
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import main
from app.hr.leave import service as leave_service
from app.hr.wfh import service as wfh_service
from app.hr.wfh.service import WfhError
from fakes import FakeDatabase

TODAY = date(2026, 11, 7)          # a Saturday
client = TestClient(main.app)
HEADERS = {"Authorization": "Bearer any-token"}


def make_login(employee_id=3, role="employee"):
    return {"employee_id": employee_id, "emp_id": f"EMP00{employee_id}", "full_name": "Test", "dept": "IT", "role": role,
            "must_change_password": False, "has_government_id": True}


def superadmin(employee_id=9):
    return {"employee_id": employee_id, "emp_id": "EMP009", "role": "superadmin"}


@pytest.fixture
def database(monkeypatch):
    monkeypatch.setattr(leave_service, "get_today", lambda: TODAY)
    return FakeDatabase().install(monkeypatch)


def check(database, employee_id=3, start=date(2026, 11, 10), end=None, day_type="full"):
    return wfh_service.check_new_wfh(database.employees[employee_id], start, end or start, day_type)


# ------------------------------------------------------------------ the rules
def test_a_normal_day_is_accepted(database):
    details = check(database)
    assert details == {"start_date": "2026-11-10", "end_date": "2026-11-10", "day_type": "full", "days": 1}


def test_apply_on_the_website_saves_a_pending_request_for_the_super_admin(database):
    result = wfh_service.apply_on_website(database.employees[3], date(2026, 11, 10), None, "full", "plumber visit")
    assert result["approver_name"] == "the super admin"
    assert result["wfh"]["status"] == "pending" and result["wfh"]["reason"] == "plumber visit"
    assert len(database.wfh_requests) == 1


def test_a_range_skips_weekends_and_holidays(database):
    assert check(database, start=date(2026, 11, 12), end=date(2026, 11, 16))["days"] == 3          # Thu, Fri, Mon


def test_a_weekend_or_a_holiday_needs_no_wfh(database):
    with pytest.raises(WfhError, match="weekend or a company holiday"):
        check(database, start=date(2026, 11, 14))                                                  # Saturday
    with pytest.raises(WfhError, match="weekend or a company holiday"):
        check(database, start=date(2026, 12, 25))                                                  # company holiday


def test_past_dates_are_allowed_only_seven_days_back(database):
    check(database, start=date(2026, 11, 2))
    with pytest.raises(WfhError, match="7 days back"):
        check(database, start=date(2026, 10, 22))


def test_one_request_covers_at_most_five_days(database):
    check(database, start=date(2026, 11, 9), end=date(2026, 11, 13))
    with pytest.raises(WfhError, match="at most 5 consecutive days"):
        check(database, start=date(2026, 11, 9), end=date(2026, 11, 15))


def test_a_half_day_is_a_single_date_and_costs_half(database):
    assert check(database, day_type="half")["days"] == 0.5
    with pytest.raises(WfhError, match="single date"):
        check(database, start=date(2026, 11, 10), end=date(2026, 11, 11), day_type="half")


def test_end_before_start_and_a_wrong_day_type_are_refused(database):
    with pytest.raises(WfhError, match="before the start"):
        check(database, start=date(2026, 11, 11), end=date(2026, 11, 10))
    with pytest.raises(WfhError, match="full or half"):
        check(database, day_type="quarter")


def test_an_inactive_employee_cannot_apply(database):
    database.employees[3]["is_active"] = False
    with pytest.raises(WfhError, match="not active"):
        check(database)


def test_two_requests_cannot_overlap_but_a_cancelled_one_does_not_count(database):
    database.add_wfh(3, "2026-11-10", "2026-11-11", 2, status="pending")
    with pytest.raises(WfhError, match="pending work from home request"):
        check(database, start=date(2026, 11, 11))
    database.wfh_requests[0]["status"] = "cancelled"
    assert check(database, start=date(2026, 11, 11))["days"] == 1


def test_a_day_of_approved_leave_cannot_also_be_wfh(database):
    database.add_leave(3, "casual", "2026-11-10", "2026-11-10", 1, status="approved")
    with pytest.raises(WfhError, match="casual leave"):
        check(database)


def test_wfh_never_uses_leave_balance(database):
    database.add_wfh(3, "2026-11-09", "2026-11-13", 5, status="approved")
    casual = next(row for row in database.get_leave_balances(3, TODAY) if row["type_code"] == "casual")
    assert casual["used_days"] == 0 and casual["pending_days"] == 0 and casual["remaining_days"] == 8


def test_the_super_admin_has_no_wfh_of_its_own(database):
    with pytest.raises(WfhError, match="no work from home of its own") as error:
        wfh_service.refuse_superadmin(superadmin())
    assert error.value.status_code == 403


# ------------------------------------------------------------------ my requests and cancelling
def test_my_requests_are_listed_newest_first_with_a_description(database):
    database.add_wfh(3, "2026-11-02", "2026-11-02", 1)
    database.add_wfh(3, "2026-11-10", "2026-11-10", 1, status="pending")
    database.add_wfh(4, "2026-11-10", "2026-11-10", 1, status="pending")             # somebody else's
    rows = wfh_service.list_my_requests(3)
    assert [row["start_date"] for row in rows] == ["2026-11-10", "2026-11-02"]
    assert rows[0]["description"].startswith("Work From Home on")
    assert [row["status"] for row in wfh_service.list_my_requests(3, "approved")] == ["approved"]


def test_only_a_pending_request_can_be_cancelled_and_only_by_its_owner(database):
    pending = database.add_wfh(3, "2026-11-10", "2026-11-10", 1, status="pending")
    approved = database.add_wfh(3, "2026-11-11", "2026-11-11", 1, status="approved")
    with pytest.raises(WfhError, match="could not find"):
        wfh_service.cancel_wfh(database.employees[4], pending["id"])
    with pytest.raises(WfhError, match="approved request cannot be cancelled"):
        wfh_service.cancel_wfh(database.employees[3], approved["id"])
    assert wfh_service.cancel_wfh(database.employees[3], pending["id"])["status"] == "cancelled"


# ------------------------------------------------------------------ deciding: only the super admin
def test_only_the_super_admin_decides_and_never_on_an_own_request(database):
    request = database.add_wfh(3, "2026-11-10", "2026-11-10", 1, status="pending")
    for approver in ({"employee_id": 2, "role": "employee"}, {"employee_id": 1, "role": "hr"}, {"employee_id": 6, "role": "pm"}):
        with pytest.raises(WfhError, match="Only the super admin") as error:
            wfh_service.decide_wfh(approver, request["id"], "approved")
        assert error.value.status_code == 403
    with pytest.raises(WfhError, match="your own request"):
        wfh_service.decide_wfh({"employee_id": 3, "role": "superadmin"}, request["id"], "approved")
    decided = wfh_service.decide_wfh(superadmin(), request["id"], "approved")
    assert decided["status"] == "approved" and decided["approver_id"] == 9


def test_a_rejection_needs_a_reason_and_a_decided_request_cannot_be_decided_again(database):
    request = database.add_wfh(3, "2026-11-10", "2026-11-10", 1, status="pending")
    with pytest.raises(WfhError, match="reason for rejecting"):
        wfh_service.decide_wfh(superadmin(), request["id"], "rejected")
    assert wfh_service.decide_wfh(superadmin(), request["id"], "rejected", "team needs cover")["decision_note"] == "team needs cover"
    with pytest.raises(WfhError, match="already rejected") as error:
        wfh_service.decide_wfh(superadmin(), request["id"], "approved")
    assert error.value.status_code == 409
    with pytest.raises(WfhError, match="not found") as error:
        wfh_service.decide_wfh(superadmin(), 999, "approved")
    assert error.value.status_code == 404


def test_only_the_super_admin_sees_the_pending_requests(database):
    request = database.add_wfh(3, "2026-11-10", "2026-11-10", 1, status="pending")
    database.add_wfh(4, "2026-11-11", "2026-11-11", 1, status="approved")
    assert wfh_service.list_approvals({"employee_id": 1, "role": "hr"}) == []
    assert wfh_service.list_approvals({"employee_id": 2, "role": "employee"}) == []
    approvals = wfh_service.list_approvals(superadmin())
    assert [item["id"] for item in approvals] == [request["id"]]
    assert approvals[0]["full_name"] == "Ananya Das" and approvals[0]["emp_id"] == "EMP003"


def test_a_confirmed_chat_request_is_checked_again_before_it_is_saved(database):
    payload = {"start_date": "2026-11-10", "end_date": "2026-11-10", "day_type": "full", "days": 1, "reason": None}
    database.add_wfh(3, "2026-11-10", "2026-11-10", 1, status="pending")             # saved in the meantime
    with pytest.raises(WfhError, match="overlaps"):
        wfh_service.run_confirmed_action(database.employees[3], {"payload": payload})
    database.wfh_requests.clear()
    message = wfh_service.run_confirmed_action(database.employees[3], {"payload": payload})
    assert message.startswith("Done. Your request #") and "sent to the super admin for approval" in message


# ------------------------------------------------------------------ the website endpoints
class Api:
    login = make_login()


@pytest.fixture
def api(monkeypatch, database):
    holder = Api()
    holder.login = make_login()
    holder.database = database
    monkeypatch.setattr(main.auth, "load_employee_from_token", lambda token: holder.login)
    return holder


def test_every_wfh_endpoint_needs_a_login(api):
    assert client.post("/wfh/apply", json={"start_date": "2026-11-10"}).status_code == 401
    assert client.get("/wfh/mine").status_code == 401
    assert client.get("/wfh/approvals").status_code == 401


def test_apply_on_the_website_endpoint(api):
    response = client.post("/wfh/apply", json={"start_date": "2026-11-10", "reason": "plumber visit"}, headers=HEADERS)
    assert response.status_code == 200
    assert response.json()["status"] == "pending" and response.json()["approver"] == "the super admin"
    assert api.database.wfh_requests[0]["reason"] == "plumber visit"
    assert api.database.leave_requests == []                                         # nothing was saved as leave


def test_a_broken_rule_is_a_400_with_a_message_and_a_wfh_code(api):
    response = client.post("/wfh/apply", json={"start_date": "2026-11-14"}, headers=HEADERS)
    assert response.status_code == 400 and response.json()["code"] == "wfh_rule"
    assert "weekend or a company holiday" in response.json()["detail"]
    assert client.post("/wfh/apply", json={"start_date": "2026-11-10", "day_type": "quarter"}, headers=HEADERS).status_code == 422


def test_the_super_admin_cannot_apply_for_themself(api):
    api.login = make_login(employee_id=9, role="superadmin")
    response = client.post("/wfh/apply", json={"start_date": "2026-11-10"}, headers=HEADERS)
    assert response.status_code == 403 and "no work from home of its own" in response.json()["detail"]


def test_my_requests_and_cancelling_them(api):
    request = api.database.add_wfh(3, "2026-11-10", "2026-11-10", 1, status="pending")
    mine = client.get("/wfh/mine", headers=HEADERS).json()
    assert mine[0]["id"] == request["id"] and mine[0]["description"].startswith("Work From Home on")
    assert client.get("/wfh/mine?status=approved", headers=HEADERS).json() == []
    assert client.get("/wfh/mine?status=bogus", headers=HEADERS).status_code == 422
    assert client.post(f"/wfh/{request['id']}/cancel", headers=HEADERS).status_code == 200
    assert api.database.wfh_requests[0]["status"] == "cancelled"
    assert client.post(f"/wfh/{request['id']}/cancel", headers=HEADERS).status_code == 400          # no longer pending


def test_approvals_and_decisions_endpoints(api):
    request = api.database.add_wfh(3, "2026-11-10", "2026-11-10", 1, status="pending")
    assert client.get("/wfh/approvals", headers=HEADERS).json() == []                                  # an employee sees nothing
    denied = client.post(f"/wfh/{request['id']}/decision", json={"decision": "approved"}, headers=HEADERS)
    assert denied.status_code == 403 and denied.json()["code"] == "wfh_rule"

    api.login = make_login(employee_id=9, role="superadmin")
    approvals = client.get("/wfh/approvals", headers=HEADERS).json()
    assert [item["id"] for item in approvals] == [request["id"]]
    assert client.post(f"/wfh/{request['id']}/decision", json={"decision": "rejected"}, headers=HEADERS).status_code == 400   # no reason
    decided = client.post(f"/wfh/{request['id']}/decision", json={"decision": "approved"}, headers=HEADERS)
    assert decided.status_code == 200 and decided.json() == {"wfh_id": request["id"], "status": "approved"}
    assert client.get("/wfh/approvals", headers=HEADERS).json() == []
