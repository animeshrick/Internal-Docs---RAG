"""Tests for what the super admin can do (app/hr/superadmin/service.py)."""
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import main
from app.hr.attendance import service as attendance_service
from app.hr.attendance.service import AttendanceError
from app.hr.leave import service as leave_service
from app.hr.leave import store as leave_store
from app.hr.leave.service import LeaveError
from app.hr.superadmin import service
from app.hr.superadmin import store as superadmin_store
from app.hr.wfh import store as wfh_store
from app.hr.wfh.service import WfhError
from fakes_attendance import FakeAttendanceDatabase, india, login_of, row_of

HR, EMPLOYEE, CEO, ADMIN = (login_of(person_id) for person_id in (1, 3, 5, 8))

CASUAL = {"code": "casual", "name": "Casual Leave", "applies_to_gender": None, "can_apply_by_chat": True, "max_days_per_request": None,
          "limit_type": "per_year", "days_allowed": 12, "count_mode": "working_days"}


@pytest.fixture
def database(monkeypatch):
    fake = FakeAttendanceDatabase().install(monkeypatch)
    monkeypatch.setattr(leave_service, "get_now", lambda: fake.now)
    monkeypatch.setattr(leave_service, "get_today", lambda: date(2026, 11, 12))
    saved = []
    fake.saved_leaves = saved
    monkeypatch.setattr(leave_store, "get_employee_row", lambda employee_id: row_of(employee_id))
    monkeypatch.setattr(leave_store, "get_leave_types", lambda: {"casual": CASUAL})
    # Count Monday to Friday only (the real store asks the database, which also skips holidays).
    def count_days(start, end, day_type, mode):
        days = sum(1 for offset in range((end - start).days + 1) if date.fromordinal(start.toordinal() + offset).weekday() < 5)
        return days * (0.5 if day_type == "half" else 1)
    monkeypatch.setattr(leave_store, "count_leave_days", count_days)
    monkeypatch.setattr(leave_store, "find_overlapping_requests", lambda *args: [])
    monkeypatch.setattr(leave_store, "get_leave_balances", lambda employee_id, on_date: [{"type_code": "casual", "remaining_days": 5}])
    def insert(fields):
        saved.append(fields)
        return dict(fields, id=len(saved))
    monkeypatch.setattr(leave_store, "insert_leave_request", insert)
    saved_wfh = []
    fake.saved_wfh = saved_wfh
    monkeypatch.setattr(wfh_store, "find_overlapping_requests", lambda *args: [])
    monkeypatch.setattr(wfh_store, "insert_request", lambda fields: saved_wfh.append(fields) or dict(fields, id=len(saved_wfh)))

    audit_entries = []
    fake.audit_entries = audit_entries

    def insert_audit(fields):
        row = dict(fields, id=len(audit_entries) + 1, created_at=fake.now.isoformat())
        audit_entries.append(row)
        return row

    monkeypatch.setattr(superadmin_store, "insert_audit_entry", insert_audit)
    monkeypatch.setattr(superadmin_store, "list_audit_entries", lambda limit=50: list(reversed(audit_entries))[:limit])
    return fake


def test_only_the_super_admin_may_use_it(database):
    for person in (HR, EMPLOYEE, CEO):
        with pytest.raises(LeaveError) as error:
            service.list_employees(person)
        assert error.value.status_code == 403


def test_leave_is_approved_at_once_even_for_an_old_date(database):
    result = service.apply_leave(ADMIN, "EMP-3", "casual", date(2026, 8, 3), date(2026, 8, 4), "full", "forgot to apply")
    row = database.saved_leaves[0]
    assert (row["status"], row["approver_id"], row["employee_id"], row["days"]) == ("approved", 8, 3, 2)
    assert "approved" in result["message"]


def test_leave_can_be_applied_for_hr(database):
    service.apply_leave(ADMIN, "EMP-1", "casual", date(2026, 11, 12), None, "full", None)
    assert database.saved_leaves[0]["employee_id"] == 1


def test_leave_still_follows_the_balance(database):
    with pytest.raises(LeaveError, match="only"):
        service.apply_leave(ADMIN, "EMP-3", "casual", date(2026, 10, 5), date(2026, 10, 13), "full", None)    # 7 working days, 5 left


@pytest.mark.parametrize("start, end", [(date(2026, 11, 7), None), (date(2026, 11, 9), date(2026, 11, 8)), (date(2026, 12, 25), None)])
def test_leave_cannot_start_or_end_on_a_week_off_or_a_holiday(database, start, end):
    with pytest.raises(LeaveError):
        service.apply_leave(ADMIN, "EMP-3", "casual", start, end, "full", None)
    assert database.saved_leaves == []


def test_leave_for_an_unknown_person(database):
    with pytest.raises(LeaveError) as error:
        service.apply_leave(ADMIN, "EMP-99", "casual", date(2026, 11, 12), None, "full", None)
    assert error.value.status_code == 404


def test_attendance_on_an_old_day_is_saved_and_evaluated(database):
    result = service.mark_attendance(ADMIN, "EMP-3", date(2026, 6, 10), "10:50", "19:05")
    row = database.get_attendance(3, "2026-06-10")
    assert (row["source"], row["status"], row["is_late"]) == ("superadmin", "present", True)
    assert result["status"] == "present"


def test_attendance_replaces_the_times_of_that_day(database):
    service.mark_attendance(ADMIN, "EMP-3", date(2026, 11, 10), "10:00", "14:00")
    service.mark_attendance(ADMIN, "EMP-3", date(2026, 11, 10), None, "19:00")
    row = database.get_attendance(3, "2026-11-10")
    assert (row["status"], row["worked_minutes"]) == ("present", 540)


@pytest.mark.parametrize("day", [date(2026, 11, 7), date(2026, 11, 8), date(2026, 12, 25)])
def test_attendance_cannot_be_set_on_a_week_off_or_a_holiday(database, day):
    with pytest.raises(AttendanceError):
        service.mark_attendance(ADMIN, "EMP-3", day, "10:00", "19:00")


def test_attendance_rules_for_the_day_and_the_person(database):
    with pytest.raises(AttendanceError, match="not come"):
        service.mark_attendance(ADMIN, "EMP-3", date(2026, 11, 13), "10:00", None)
    with pytest.raises(AttendanceError, match="no attendance"):
        service.mark_attendance(ADMIN, "EMP-5", date(2026, 11, 10), "10:00", None)      # the CEO
    with pytest.raises(AttendanceError, match="give the check-in"):
        service.mark_attendance(ADMIN, "EMP-3", date(2026, 11, 10), None, None)
    with pytest.raises(AttendanceError, match="check-in"):
        service.mark_attendance(ADMIN, "EMP-3", date(2026, 11, 10), None, "19:00")      # no check-in saved for that day yet


def test_the_super_admin_sees_everyone(database):
    assert attendance_service.get_access_level(ADMIN) == "superadmin"
    assert {person["emp_id"] for person in attendance_service.list_visible_people(ADMIN)} >= {"EMP-1", "EMP-3", "EMP-7"}
    assert attendance_service.can_view(ADMIN, HR) is True and attendance_service.can_view(HR, ADMIN) is False
    assert attendance_service.list_correction_inbox(ADMIN) == []          # the team pages work


def test_the_super_admin_has_no_attendance_or_leave_of_its_own(database):
    for action in (lambda: attendance_service.get_today_state(ADMIN), lambda: attendance_service.check_in(ADMIN, "1.2.3.4"),
                   lambda: attendance_service.get_my_month(ADMIN, None), lambda: attendance_service.list_my_corrections(ADMIN),
                   lambda: attendance_service.create_correction(ADMIN, date(2026, 11, 10), "10:00", "19:00", "forgot")):
        with pytest.raises(AttendanceError) as error:
            action()
        assert error.value.status_code == 403
    with pytest.raises(LeaveError) as leave_error:
        leave_service.refuse_superadmin(ADMIN)
    assert leave_error.value.status_code == 403


def test_nothing_can_be_saved_for_the_super_admin_account(database):
    assert "EMP-8" not in {person["emp_id"] for person in service.list_employees(ADMIN)}
    with pytest.raises(LeaveError):
        service.apply_leave(ADMIN, "EMP-8", "casual", date(2026, 11, 12), None, "full", None)
    with pytest.raises(AttendanceError, match="no attendance"):
        service.mark_attendance(ADMIN, "EMP-8", date(2026, 11, 10), "10:00", None)


def test_a_confidential_super_admin_keeps_the_team_pages(database):
    assert attendance_service.get_access_level(dict(ADMIN, is_confidential=True)) == "superadmin"


# ------------------------------------------------------------------ the checks, said about the employee
def test_a_zero_balance_gives_a_clear_message_with_the_name(database, monkeypatch):
    monkeypatch.setattr(leave_store, "get_leave_balances", lambda employee_id, on_date: [{"type_code": "casual", "remaining_days": 0}])
    with pytest.raises(LeaveError) as error:
        service.apply_leave(ADMIN, "EMP-3", "casual", date(2026, 11, 12), None, "full", None)
    assert str(error.value) == "Ann Employee has only 0 days of Casual Leave left for FY 2026-27, and this request needs 1 day."
    assert database.saved_leaves == []


def test_the_balance_is_checked_for_the_leave_year_of_the_start_date(database, monkeypatch):
    asked = []
    monkeypatch.setattr(leave_store, "get_leave_balances", lambda employee_id, on_date: asked.append(on_date) or [{"type_code": "casual", "remaining_days": 5}])
    service.apply_leave(ADMIN, "EMP-3", "casual", date(2026, 2, 3), None, "full", None)
    assert asked == [date(2026, 2, 3)]


def test_the_page_can_ask_for_the_balances(database):
    assert service.get_leave_balances(ADMIN, "EMP-3", date(2026, 11, 12))[0]["remaining_days"] == 5
    with pytest.raises(LeaveError):
        service.get_leave_balances(HR, "EMP-3", date(2026, 11, 12))
    with pytest.raises(LeaveError):
        service.get_leave_balances(ADMIN, "EMP-99", date(2026, 11, 12))


def test_an_overlapping_leave_names_the_employee(database, monkeypatch):
    monkeypatch.setattr(leave_store, "find_overlapping_requests", lambda *args: [{"status": "approved", "leave_type": "casual", "start_date": "2026-11-12", "end_date": "2026-11-13"}])
    with pytest.raises(LeaveError, match="Ann Employee already has a approved casual leave"):
        service.apply_leave(ADMIN, "EMP-3", "casual", date(2026, 11, 12), None, "full", None)


def test_a_leave_type_for_the_other_gender_is_refused(database, monkeypatch):
    monkeypatch.setitem(CASUAL, "applies_to_gender", "Female")
    try:
        with pytest.raises(LeaveError, match="not available for Ann Employee"):
            service.apply_leave(ADMIN, "EMP-3", "casual", date(2026, 11, 12), None, "full", None)
    finally:
        CASUAL["applies_to_gender"] = None


def test_the_longest_request_and_a_bad_end_date_are_refused(database, monkeypatch):
    monkeypatch.setitem(CASUAL, "max_days_per_request", 2)
    with pytest.raises(LeaveError, match="at most 2"):
        service.apply_leave(ADMIN, "EMP-3", "casual", date(2026, 11, 9), date(2026, 11, 12), "full", None)
    with pytest.raises(LeaveError):
        service.apply_leave(ADMIN, "EMP-3", "casual", date(2026, 11, 12), date(2026, 11, 10), "full", None)


# ------------------------------------------------------------------ work from home applied by the super admin
def test_wfh_is_approved_at_once_even_for_an_old_date_and_never_touches_leave(database):
    result = service.apply_wfh(ADMIN, "EMP-3", date(2026, 8, 3), date(2026, 8, 4), "full", "forgot to apply")
    row = database.saved_wfh[0]
    assert (row["status"], row["approver_id"], row["employee_id"], row["days"]) == ("approved", 8, 3, 2)
    assert database.saved_leaves == []
    assert "Work From Home for" in result["message"] and "approved" in result["message"]


def test_wfh_by_the_super_admin_writes_an_audit_entry(database):
    service.apply_wfh(ADMIN, "EMP-3", date(2026, 11, 12), None, "full", "forgot to apply")
    entry = database.audit_entries[0]
    assert entry["action"] == "wfh_applied" and entry["target_emp_id"] == "EMP-3"
    assert entry["details"]["reason"] == "forgot to apply" and entry["details"]["days"] == 1


def test_wfh_by_the_super_admin_follows_the_same_barriers(database):
    for person in (HR, EMPLOYEE, CEO):
        with pytest.raises(LeaveError) as error:
            service.apply_wfh(person, "EMP-3", date(2026, 11, 12), None, "full", None)
        assert error.value.status_code == 403
    with pytest.raises(WfhError, match="could not find"):
        service.apply_wfh(ADMIN, "EMP-99", date(2026, 11, 12), None, "full", None)
    with pytest.raises(WfhError, match="no work from home of its own"):
        service.apply_wfh(ADMIN, "EMP-8", date(2026, 11, 12), None, "full", None)
    with pytest.raises(WfhError, match="week off"):
        service.apply_wfh(ADMIN, "EMP-3", date(2026, 11, 14), None, "full", None)                  # Saturday
    with pytest.raises(WfhError, match="company holiday"):
        service.apply_wfh(ADMIN, "EMP-3", date(2026, 12, 25), None, "full", None)
    assert database.saved_wfh == []


# ------------------------------------------------------------------ the audit trail
def test_applying_leave_writes_an_audit_entry(database):
    service.apply_leave(ADMIN, "EMP-3", "casual", date(2026, 11, 12), None, "full", "forgot to apply")
    entry = database.audit_entries[0]
    assert (entry["actor_emp_id"], entry["target_emp_id"], entry["action"]) == ("EMP-8", "EMP-3", "leave_applied")
    assert entry["details"]["leave_type"] == "casual" and entry["details"]["reason"] == "forgot to apply"


def test_marking_attendance_writes_an_audit_entry(database):
    service.mark_attendance(ADMIN, "EMP-3", date(2026, 11, 10), "10:00", "19:00")
    entry = database.audit_entries[0]
    assert (entry["actor_emp_id"], entry["target_emp_id"], entry["action"]) == ("EMP-8", "EMP-3", "attendance_set")
    assert entry["details"]["work_date"] == "2026-11-10" and entry["details"]["status"] == "present"


def test_a_failed_attempt_leaves_no_audit_entry(database):
    with pytest.raises(LeaveError):
        service.apply_leave(ADMIN, "EMP-99", "casual", date(2026, 11, 12), None, "full", None)
    assert database.audit_entries == []


def test_an_audit_logging_problem_never_blocks_the_save(database, monkeypatch):
    def broken_insert(fields):
        raise RuntimeError("the database is unreachable")
    monkeypatch.setattr(superadmin_store, "insert_audit_entry", broken_insert)
    result = service.apply_leave(ADMIN, "EMP-3", "casual", date(2026, 11, 12), None, "full", None)
    assert "approved" in result["message"]
    assert database.saved_leaves[0]["employee_id"] == 3


def test_only_the_super_admin_may_read_the_audit_log(database):
    with pytest.raises(LeaveError) as error:
        service.list_audit_log(HR)
    assert error.value.status_code == 403


def test_the_audit_log_is_newest_first(database):
    service.apply_leave(ADMIN, "EMP-3", "casual", date(2026, 11, 12), None, "full", None)
    service.mark_attendance(ADMIN, "EMP-3", date(2026, 11, 10), "10:00", "19:00")
    log = service.list_audit_log(ADMIN)
    assert [entry["action"] for entry in log] == ["attendance_set", "leave_applied"]


# ------------------------------------------------------------------ the employee report
ANN = 3          # Ann Employee, the person most report tests are about


def save_day(database, person_id, day_text, check_in_text, check_out_text):
    """Save one day the way the super admin does, so the stored marks come from the rules of that moment."""
    attendance_service.write_day(person_id, day_text, india(day_text, check_in_text), india(day_text, check_out_text) if check_out_text else None,
                                 "self", attendance_service.read_settings())


def add_leave(database, person_id, leave_type, start_text, end_text, days, day_type="full"):
    database.leaves.append({"employee_id": person_id, "leave_type": leave_type, "start_date": start_text, "end_date": end_text,
                            "day_type": day_type, "days": days})


def find_row(report, emp_id):
    return next(row for row in report["employees"] if row["emp_id"] == emp_id)


def test_only_the_super_admin_may_read_the_report(database):
    for person in (HR, EMPLOYEE, CEO):
        with pytest.raises(LeaveError) as error:
            service.get_employee_report(person, None, None)
        assert error.value.status_code == 403


def test_the_report_lists_only_people_who_have_attendance(database):
    report = service.get_employee_report(ADMIN, None, None)
    # HR, PM, two employees and a second HR. Not the CEO, the CTO (confidential) or the super admin.
    assert [row["emp_id"] for row in report["employees"]] == ["EMP-1", "EMP-2", "EMP-3", "EMP-4", "EMP-7"]


def test_late_is_after_the_current_late_time_and_early_is_before_7_pm(database):
    # Saved while the late time was still 10:45, so none of these days carries a late mark.
    save_day(database, ANN, "2026-11-09", "10:30", "19:10")     # Mon: in after 10:15, out after 7 PM
    save_day(database, ANN, "2026-11-10", "10:15", "18:30")     # Tue: in at exactly 10:15 (not late), out before 7 PM
    save_day(database, ANN, "2026-11-11", "09:30", "14:30")     # Wed: 5 hours, out at or before 3 PM, so a half day that ended before 7 PM
    assert not any(row["is_late"] for row in database.attendance)
    database.settings["late_after"] = "10:15:00"                # the new late time

    row = find_row(service.get_employee_report(ADMIN, date(2026, 11, 9), date(2026, 11, 12)), "EMP-3")
    assert row["late_check_ins"] == 1
    assert row["early_leaves"] == 2
    assert (row["present_days"], row["half_days"], row["absent_days"]) == (2, 1, 0)
    assert row["worked_minutes"] == 520 + 495 + 300


def test_a_person_with_no_records_is_absent_for_each_working_day(database):
    row = find_row(service.get_employee_report(ADMIN, date(2026, 11, 9), date(2026, 11, 12)), "EMP-4")
    assert row["absent_days"] == 3          # Mon, Tue, Wed. Today (Thu) is not over yet, so it is "not checked in", not absent.
    assert (row["late_check_ins"], row["early_leaves"], row["leave_days_total"]) == (0, 0, 0)


def test_a_day_with_no_check_out_is_counted_on_its_own(database):
    save_day(database, ANN, "2026-11-10", "10:00", None)
    row = find_row(service.get_employee_report(ADMIN, date(2026, 11, 9), date(2026, 11, 12)), "EMP-3")
    assert row["no_check_out_days"] == 1
    assert row["early_leaves"] == 0


def test_leave_taken_is_added_up_per_type_and_cut_at_the_edges_of_the_period(database, monkeypatch):
    monkeypatch.setattr(leave_store, "get_leave_types", lambda: {"casual": CASUAL})
    add_leave(database, ANN, "casual", "2026-10-29", "2026-11-03", 4)          # starts before the period: only Mon 2 Nov and Tue 3 Nov are inside
    add_leave(database, ANN, "casual", "2026-11-09", "2026-11-10", 2)
    add_leave(database, ANN, "casual", "2026-11-11", "2026-11-11", 0.5, day_type="half")
    database.wfh.append({"employee_id": ANN, "start_date": "2026-11-05", "end_date": "2026-11-05", "day_type": "full", "days": 1})
    add_leave(database, 4, "casual", "2026-10-01", "2026-10-02", 2)            # before the period: not counted

    report = service.get_employee_report(ADMIN, date(2026, 11, 1), date(2026, 11, 12))
    row = find_row(report, "EMP-3")
    assert row["leave_days"] == {"casual": 4.5}
    assert row["leave_days_total"] == 4.5
    assert row["wfh_days"] == 1                      # work from home is not leave taken
    assert find_row(report, "EMP-4")["leave_days_total"] == 0
    assert report["leave_types"] == [{"code": "casual", "name": "Casual Leave"}]


def test_a_calendar_day_leave_that_crosses_the_period_counts_every_day_inside(database, monkeypatch):
    maternity = dict(CASUAL, code="maternity", name="Maternity Leave", count_mode="calendar_days")
    monkeypatch.setattr(leave_store, "get_leave_types", lambda: {"maternity": maternity})
    add_leave(database, ANN, "maternity", "2026-10-25", "2026-11-04", 11)
    row = find_row(service.get_employee_report(ADMIN, date(2026, 11, 1), date(2026, 11, 12)), "EMP-3")
    assert row["leave_days"] == {"maternity": 4}     # 1, 2, 3 and 4 November, the Sunday included


def test_a_leave_type_that_was_switched_off_still_gets_a_column(database, monkeypatch):
    monkeypatch.setattr(leave_store, "get_leave_types", lambda: {"casual": CASUAL})
    add_leave(database, ANN, "old_type", "2026-11-09", "2026-11-09", 1)
    report = service.get_employee_report(ADMIN, date(2026, 11, 1), date(2026, 11, 12))
    assert {"code": "old_type", "name": "old_type"} in report["leave_types"]
    assert find_row(report, "EMP-3")["leave_days"] == {"old_type": 1}


def test_the_working_days_skip_weekends_and_company_holidays(database):
    database.set_time("10:05", "2026-12-28")        # a Monday, so the whole of Christmas week is in the past
    report = service.get_employee_report(ADMIN, date(2026, 12, 21), date(2026, 12, 28))
    assert report["working_days"] == 5              # Mon 21 to Fri 25 and Mon 28, less Christmas on Fri 25


def test_the_default_period_is_this_month_up_to_today(database):
    report = service.get_employee_report(ADMIN, None, None)
    assert (report["start_date"], report["end_date"]) == ("2026-11-01", "2026-11-12")
    assert (report["late_after"], report["office_end"]) == ("10:45", "19:00")      # what the settings table says


def test_an_end_date_in_the_future_is_cut_back_to_today(database):
    report = service.get_employee_report(ADMIN, date(2026, 11, 2), date(2026, 12, 31))
    assert report["end_date"] == "2026-11-12"


@pytest.mark.parametrize("start, end", [
    (date(2026, 11, 20), None),                     # starts in the future
    (date(2026, 11, 10), date(2026, 11, 5)),        # ends before it starts
    (date(2025, 1, 1), date(2026, 11, 12)),         # longer than one year
])
def test_a_wrong_period_is_refused(database, start, end):
    with pytest.raises(AttendanceError):
        service.get_employee_report(ADMIN, start, end)


# ---- the HTTP endpoint
client = TestClient(main.app)
HEADERS = {"Authorization": "Bearer t"}


@pytest.fixture
def api(monkeypatch, database):
    class Holder:
        employee = dict(ADMIN, must_change_password=False, has_government_id=True)
    holder = Holder()
    monkeypatch.setattr(main.auth, "load_employee_from_token", lambda token: holder.employee)
    return holder


def test_the_report_endpoint_gives_the_report_to_the_super_admin(api):
    response = client.get("/superadmin/employee-report?start_date=2026-11-09&end_date=2026-11-12", headers=HEADERS)
    assert response.status_code == 200
    body = response.json()
    assert (body["start_date"], body["end_date"]) == ("2026-11-09", "2026-11-12")
    assert len(body["employees"]) == 5


def test_the_report_endpoint_refuses_everybody_else(api):
    for person in (HR, EMPLOYEE, CEO):
        api.employee = dict(person, must_change_password=False, has_government_id=True)
        assert client.get("/superadmin/employee-report", headers=HEADERS).status_code == 403


def test_the_report_endpoint_explains_a_wrong_period(api):
    response = client.get("/superadmin/employee-report?start_date=2026-11-10&end_date=2026-11-05", headers=HEADERS)
    assert response.status_code == 400
    assert "start date" in response.json()["detail"]
    assert client.get("/superadmin/employee-report?start_date=not-a-date", headers=HEADERS).status_code == 422


# ------------------------------------------------------------------ company holidays
CHRISTMAS = "2026-12-25"          # the one holiday the fake database starts with
NEW_YEAR = date(2027, 1, 1)


def holiday_days(database):
    return sorted(database.holidays)


def test_only_the_super_admin_may_change_holidays(database):
    for person in (HR, EMPLOYEE, CEO):
        with pytest.raises(LeaveError) as error:
            service.add_holiday(person, NEW_YEAR, "New Year")
        assert error.value.status_code == 403
        with pytest.raises(LeaveError) as error:
            service.edit_holiday(person, date(2026, 12, 25), date(2026, 12, 25), "Xmas")
        assert error.value.status_code == 403
        with pytest.raises(LeaveError) as error:
            service.remove_holiday(person, date(2026, 12, 25))
        assert error.value.status_code == 403
    assert database.holidays == {CHRISTMAS: "Christmas"}
    assert database.audit_entries == []


def test_a_holiday_can_be_added(database):
    result = service.add_holiday(ADMIN, NEW_YEAR, "New Year")
    assert result["holiday"] == {"holiday_date": "2027-01-01", "name": "New Year"}
    assert database.holidays == {CHRISTMAS: "Christmas", "2027-01-01": "New Year"}
    # the list everybody reads shows it, in date order
    assert [row["holiday_date"] for row in attendance_service.list_company_holidays()] == [CHRISTMAS, "2027-01-01"]


def test_the_holiday_name_is_tidied_and_must_not_be_empty_or_too_long(database):
    service.add_holiday(ADMIN, NEW_YEAR, "  New   Year \n")
    assert database.holidays["2027-01-01"] == "New Year"
    with pytest.raises(LeaveError, match="name") as error:
        service.add_holiday(ADMIN, date(2027, 1, 26), "   ")
    assert error.value.status_code == 400
    with pytest.raises(LeaveError, match="at most 100"):
        service.add_holiday(ADMIN, date(2027, 1, 26), "x" * 101)
    assert len(database.holidays) == 2


def test_a_holiday_on_a_weekend_is_allowed(database):
    service.add_holiday(ADMIN, date(2026, 12, 26), "Boxing Day")      # a Saturday
    assert database.holidays["2026-12-26"] == "Boxing Day"


def test_a_second_holiday_on_the_same_day_is_refused_and_names_the_first(database):
    with pytest.raises(LeaveError, match="Christmas") as error:
        service.add_holiday(ADMIN, date(2026, 12, 25), "Xmas")
    assert error.value.status_code == 409
    assert database.holidays == {CHRISTMAS: "Christmas"}
    assert database.audit_entries == []


def test_a_day_added_by_someone_else_at_the_same_moment_is_still_refused(database, monkeypatch):
    # The check says "free", then the database says the day is taken (the other super admin was faster).
    monkeypatch.setattr(attendance_service.attendance_store, "get_holiday", lambda holiday_date: None)
    with pytest.raises(LeaveError) as error:
        service.add_holiday(ADMIN, date(2026, 12, 25), "Xmas")
    assert error.value.status_code == 409


@pytest.mark.parametrize("day", [date(26, 12, 25), date(1999, 12, 31), date(2101, 1, 1)])
def test_a_year_that_is_probably_a_typing_slip_is_refused(database, day):
    with pytest.raises(LeaveError, match="year"):
        service.add_holiday(ADMIN, day, "Typo day")
    assert database.holidays == {CHRISTMAS: "Christmas"}


def test_a_holiday_can_be_renamed(database):
    result = service.edit_holiday(ADMIN, date(2026, 12, 25), date(2026, 12, 25), "Christmas Day")
    assert database.holidays == {CHRISTMAS: "Christmas Day"}
    assert result["holiday"]["name"] == "Christmas Day"


def test_a_holiday_can_be_moved_to_another_day(database):
    service.edit_holiday(ADMIN, date(2026, 12, 25), date(2026, 12, 24), "Christmas Eve")
    assert database.holidays == {"2026-12-24": "Christmas Eve"}


def test_a_holiday_cannot_be_moved_onto_a_day_that_has_another_holiday(database):
    service.add_holiday(ADMIN, NEW_YEAR, "New Year")
    with pytest.raises(LeaveError, match="New Year") as error:
        service.edit_holiday(ADMIN, date(2026, 12, 25), NEW_YEAR, "Christmas")
    assert error.value.status_code == 409
    assert database.holidays == {CHRISTMAS: "Christmas", "2027-01-01": "New Year"}


def test_editing_a_holiday_that_is_gone_says_so(database):
    with pytest.raises(LeaveError) as error:
        service.edit_holiday(ADMIN, date(2027, 3, 3), date(2027, 3, 4), "Holi")
    assert error.value.status_code == 404
    assert "Holi" not in database.holidays.values()


def test_saving_a_holiday_without_changing_anything_does_nothing(database):
    entries_before = len(database.audit_entries)
    result = service.edit_holiday(ADMIN, date(2026, 12, 25), date(2026, 12, 25), " Christmas ")
    assert result["message"] == "Nothing was changed."
    assert len(database.audit_entries) == entries_before


def test_a_holiday_can_be_removed(database):
    result = service.remove_holiday(ADMIN, date(2026, 12, 25))
    assert database.holidays == {}
    assert "Christmas" in result["message"]


def test_removing_a_holiday_that_is_gone_says_so(database):
    with pytest.raises(LeaveError) as error:
        service.remove_holiday(ADMIN, date(2027, 3, 3))
    assert error.value.status_code == 404
    assert database.audit_entries == []


def test_every_holiday_change_is_written_to_the_audit_log(database):
    service.add_holiday(ADMIN, NEW_YEAR, "New Year")
    service.edit_holiday(ADMIN, NEW_YEAR, date(2027, 1, 2), "New Year break")
    service.remove_holiday(ADMIN, date(2027, 1, 2))
    added, edited, removed = database.audit_entries
    assert (added["action"], removed["action"], edited["action"]) == ("holiday_added", "holiday_removed", "holiday_edited")
    assert added["details"] == {"holiday_date": "2027-01-01", "name": "New Year"}
    assert edited["details"] == {"from_date": "2027-01-01", "from_name": "New Year", "to_date": "2027-01-02", "to_name": "New Year break"}
    assert removed["details"] == {"holiday_date": "2027-01-02", "name": "New Year break"}
    # a holiday is for the whole company, so there is no employee on the entry
    for entry in database.audit_entries:
        assert (entry["actor_emp_id"], entry["target_id"], entry["target_emp_id"]) == ("EMP-8", None, None)


def test_the_audit_log_shows_holiday_changes_to_the_super_admin(database):
    service.add_holiday(ADMIN, NEW_YEAR, "New Year")
    log = service.list_audit_log(ADMIN)
    assert [entry["action"] for entry in log] == ["holiday_added"]


def test_an_audit_logging_problem_never_blocks_a_holiday_change(database, monkeypatch):
    def broken_insert(fields):
        raise RuntimeError("the audit table does not allow holiday rows yet")
    monkeypatch.setattr(superadmin_store, "insert_audit_entry", broken_insert)
    service.add_holiday(ADMIN, NEW_YEAR, "New Year")
    service.remove_holiday(ADMIN, date(2026, 12, 25))
    assert database.holidays == {"2027-01-01": "New Year"}


# ---- the HTTP endpoints
def test_the_holiday_endpoints_add_edit_and_remove(api):
    added = client.post("/superadmin/holidays", json={"holiday_date": "2027-01-26", "name": "Republic Day"}, headers=HEADERS)
    assert added.status_code == 200 and added.json()["holiday"] == {"holiday_date": "2027-01-26", "name": "Republic Day"}

    edited = client.post("/superadmin/holidays/2027-01-26", json={"holiday_date": "2027-01-27", "name": "Republic Day (moved)"}, headers=HEADERS)
    assert edited.status_code == 200
    listed = client.get("/holidays", headers=HEADERS).json()
    assert [(row["holiday_date"], row["name"]) for row in listed] == [("2026-12-25", "Christmas"), ("2027-01-27", "Republic Day (moved)")]

    removed = client.delete("/superadmin/holidays/2027-01-27", headers=HEADERS)
    assert removed.status_code == 200
    assert [row["holiday_date"] for row in client.get("/holidays", headers=HEADERS).json()] == ["2026-12-25"]


def test_the_holiday_endpoints_refuse_everybody_else(api):
    for person in (HR, EMPLOYEE, CEO):
        api.employee = dict(person, must_change_password=False, has_government_id=True)
        assert client.post("/superadmin/holidays", json={"holiday_date": "2027-01-26", "name": "x"}, headers=HEADERS).status_code == 403
        assert client.post("/superadmin/holidays/2026-12-25", json={"holiday_date": "2026-12-25", "name": "x"}, headers=HEADERS).status_code == 403
        assert client.delete("/superadmin/holidays/2026-12-25", headers=HEADERS).status_code == 403
    assert [row["holiday_date"] for row in client.get("/holidays", headers=HEADERS).json()] == ["2026-12-25"]


def test_the_holiday_endpoints_explain_their_problems(api):
    taken = client.post("/superadmin/holidays", json={"holiday_date": "2026-12-25", "name": "Xmas"}, headers=HEADERS)
    assert taken.status_code == 409 and "Christmas" in taken.json()["detail"]
    assert client.post("/superadmin/holidays/2027-03-03", json={"holiday_date": "2027-03-03", "name": "Holi"}, headers=HEADERS).status_code == 404
    assert client.delete("/superadmin/holidays/2027-03-03", headers=HEADERS).status_code == 404
    assert client.post("/superadmin/holidays", json={"holiday_date": "not-a-date", "name": "x"}, headers=HEADERS).status_code == 422
    assert client.post("/superadmin/holidays", json={"holiday_date": "2027-01-26", "name": ""}, headers=HEADERS).status_code == 422
    assert client.delete("/superadmin/holidays/not-a-date", headers=HEADERS).status_code == 422
