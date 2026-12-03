"""
hr/superadmin/service.py - what the super admin can do for other people.

    - Apply leave for anyone. It is approved at once, on any past date, and still follows the balance rules.
    - Set the check-in and check-out times of anyone on any past day.
Weekends and company holidays are a barrier for both: nothing can be saved on those days.
    - Read the employee report: every employee's attendance, leave taken, late check-ins and early leaves for a period.
    - Add, edit and remove company holidays. Everyone reads the list on the Holiday list page; only the super admin changes it.

Every change made here for someone else is also written to the audit log (sql/13_superadmin_audit.sql),
so there is always a record of who did what, for whom, and when - see list_audit_log below.
"""
import logging
from datetime import date, timedelta

from app.hr.attendance import service as attendance_service
from app.hr.attendance import store as attendance_store
from app.hr.attendance.service import AttendanceError
from app.hr.leave import service as leave_service
from app.hr.leave import store as leave_store
from app.hr.leave.service import LeaveError
from app.hr.superadmin import store as superadmin_store
from app.hr.wfh import service as wfh_service
from app.hr.wfh.service import WfhError
from app.core.logs import ERROR_LOG, write_log

SUPERADMIN_NOTE = "Applied by super admin"


def require_superadmin(admin):
    if admin.get("role") != "superadmin":
        raise LeaveError("Only the super admin can do this.", 403)


def list_employees(admin):
    """Everyone active, for the pickers on the super admin page."""
    require_superadmin(admin)
    return [{"emp_id": person["emp_id"], "full_name": person["full_name"], "dept": person.get("dept"), "role": person.get("role") or "employee",
             "has_attendance": attendance_service.get_access_level(person) is not None}
            for person in attendance_store.list_people() if person.get("role") != "superadmin"]    # the super admin has no leave or attendance


def list_leave_types(admin):
    require_superadmin(admin)
    return [{"code": leave_type["code"], "name": leave_type["name"]} for leave_type in leave_store.get_leave_types().values()]


def find_person(emp_id_text):
    wanted = (emp_id_text or "").strip().lower()
    for person in attendance_store.list_people():
        if str(person["emp_id"]).lower() == wanted:
            return person
    return None


def check_working_day(day, error_class):
    """The barrier: a week off or a company holiday cannot be used."""
    if day.weekday() >= 5:
        raise error_class(f"{day.isoformat()} is a week off (Saturday or Sunday), so nothing can be saved on it.")
    holidays = attendance_store.list_holidays(day.isoformat(), day.isoformat())
    if holidays:
        raise error_class(f"{day.isoformat()} is a company holiday ({holidays[0]['name']}), so nothing can be saved on it.")


def get_leave_balances(admin, emp_id_text, on_date):
    """The leave balances of one person for the leave year of on_date, so the page can warn before saving."""
    require_superadmin(admin)
    person = find_person(emp_id_text)
    if person is None:
        raise LeaveError("I could not find an active employee with that ID.", 404)
    leave_service.refuse_superadmin(person)
    return leave_store.get_leave_balances(person["id"], on_date)


def record_audit_entry(admin, person, action, details):
    """Write one audit row. Best-effort, like the chat history save: a logging problem here
    must never stop the leave or attendance change that already succeeded."""
    try:
        superadmin_store.insert_audit_entry({
            "actor_id": admin["employee_id"], "actor_emp_id": admin["emp_id"],
            "target_id": person["id"], "target_emp_id": person["emp_id"],
            "action": action, "details": details,
        })
    except Exception:
        write_log(ERROR_LOG, f"Could not save the super admin audit entry for {action} on {person['emp_id']}", log_level=logging.ERROR, exc_info=True)


def apply_leave(admin, emp_id_text, leave_type_code, start_date, end_date, day_type, reason):
    """Apply and approve leave for one person. Past dates are allowed, and a supporting document is not needed."""
    require_superadmin(admin)
    person = find_person(emp_id_text)
    if person is None:
        raise LeaveError("I could not find an active employee with that ID.", 404)
    leave_service.refuse_superadmin(person)
    employee_row = leave_store.get_employee_row(person["id"])
    end_date = end_date or start_date
    check_working_day(start_date, LeaveError)
    check_working_day(end_date, LeaveError)
    details = leave_service.check_new_leave(employee_row, leave_type_code, start_date, end_date, day_type, applied_by_chat=False,
                                            skip_backdate_limit=True, require_document=False,
                                            person_label=person["full_name"])
    try:
        saved_row = leave_store.insert_leave_request({
            "employee_id": employee_row["id"], "leave_type": details["leave_type"], "start_date": details["start_date"],
            "end_date": details["end_date"], "day_type": details["day_type"], "days": details["days"], "reason": reason,
            "status": "approved", "approver_id": admin["employee_id"], "decided_at": leave_service.get_now().isoformat(),
            "decision_note": SUPERADMIN_NOTE,
        })
    except leave_store.LeaveOverlapError:
        raise LeaveError("That person already has a leave on these dates.", 409)
    record_audit_entry(admin, person, "leave_applied", {
        "leave_id": saved_row["id"], "leave_type": details["leave_type"], "start_date": str(details["start_date"]),
        "end_date": str(details["end_date"]), "days": details["days"], "reason": reason,
    })
    return {"leave_id": saved_row["id"], "message": f"{details['leave_type_name']} for {person['full_name']} "
            f"({leave_service.format_days(details['days'])} days) was saved and approved."}


def apply_wfh(admin, emp_id_text, start_date, end_date, day_type, reason):
    """Apply and approve work from home for one person (chat only). Past dates are allowed, like apply_leave."""
    require_superadmin(admin)
    person = find_person(emp_id_text)
    if person is None:
        raise WfhError("I could not find an active employee with that ID.", 404)
    wfh_service.refuse_superadmin(person)
    employee_row = leave_store.get_employee_row(person["id"])
    end_date = end_date or start_date
    check_working_day(start_date, WfhError)
    check_working_day(end_date, WfhError)
    details = wfh_service.check_new_wfh(employee_row, start_date, end_date, day_type, skip_backdate_limit=True, person_label=person["full_name"])
    saved = wfh_service.save_wfh_request(employee_row, details, reason, extra_fields={
        "status": "approved", "approver_id": admin["employee_id"], "decided_at": leave_service.get_now().isoformat(),
        "decision_note": SUPERADMIN_NOTE})
    saved_row = saved["wfh"]
    record_audit_entry(admin, person, "wfh_applied", {
        "wfh_id": saved_row["id"], "start_date": str(details["start_date"]), "end_date": str(details["end_date"]),
        "day_type": details["day_type"], "days": details["days"], "reason": reason,
    })
    return {"wfh_id": saved_row["id"], "message": f"Work From Home for {person['full_name']} "
            f"({leave_service.format_days(details['days'])} days) was saved and approved."}


def mark_attendance(admin, emp_id_text, work_date, check_in_text, check_out_text):
    """Set the times of one person on one past (or current) day. Replaces the times already saved for that day."""
    require_superadmin(admin)
    person = find_person(emp_id_text)
    if person is None:
        raise AttendanceError("I could not find an active employee with that ID.", 404)
    if person.get("role") == "superadmin" or attendance_service.get_access_level(person) is None:
        raise AttendanceError(f"{person['full_name']} has no attendance.", 400)
    if work_date > attendance_service.get_today():
        raise AttendanceError("That day has not come yet.")
    check_working_day(work_date, AttendanceError)

    requested_in = attendance_service.parse_clock_text(check_in_text, "check-in time")
    requested_out = attendance_service.parse_clock_text(check_out_text, "check-out time")
    if requested_in is None and requested_out is None:
        raise AttendanceError("Please give the check-in time, the check-out time, or both.")
    in_moment = attendance_service.make_moment(work_date, requested_in) if requested_in else None
    out_moment = attendance_service.make_moment(work_date, requested_out) if requested_out else None
    saved = attendance_service.write_day(person["id"], work_date.isoformat(), in_moment, out_moment, "superadmin", attendance_service.read_settings())
    record_audit_entry(admin, person, "attendance_set", {
        "work_date": work_date.isoformat(), "check_in_time": check_in_text, "check_out_time": check_out_text,
        "status": saved["status"], "is_late": saved["is_late"], "is_early_leave": saved["is_early_leave"],
    })
    return {"message": f"Attendance of {person['full_name']} on {work_date.isoformat()} was saved.", "status": saved["status"],
            "is_late": saved["is_late"], "is_early_leave": saved["is_early_leave"], "worked_minutes": saved["worked_minutes"]}


def list_audit_log(admin, limit=50):
    """Recent super admin actions, newest first - who did what, for whom, and when."""
    require_superadmin(admin)
    return superadmin_store.list_audit_entries(limit)


# ------------------------------------------------------------------ company holidays
MAXIMUM_HOLIDAY_NAME_LENGTH = 100
EARLIEST_HOLIDAY_YEAR = 2000     # a typed year such as 0026 or 2062 is almost always a typing slip
LATEST_HOLIDAY_YEAR = 2100


def record_company_audit_entry(admin, action, details):
    """Like record_audit_entry, for a change that belongs to the whole company and not to one employee (no target).
    Best-effort too: if it fails, the holiday change that already succeeded stays."""
    try:
        superadmin_store.insert_audit_entry({
            "actor_id": admin["employee_id"], "actor_emp_id": admin["emp_id"],
            "target_id": None, "target_emp_id": None,
            "action": action, "details": details,
        })
    except Exception:
        write_log(ERROR_LOG, f"Could not save the super admin audit entry for {action}", log_level=logging.ERROR, exc_info=True)


def clean_holiday_name(name_text):
    """Single spaces, not empty, not too long."""
    name = " ".join((name_text or "").split())
    if not name:
        raise LeaveError("Please give the holiday a name.")
    if len(name) > MAXIMUM_HOLIDAY_NAME_LENGTH:
        raise LeaveError(f"The holiday name can be at most {MAXIMUM_HOLIDAY_NAME_LENGTH} characters.")
    return name


def check_holiday_date(holiday_date):
    if not EARLIEST_HOLIDAY_YEAR <= holiday_date.year <= LATEST_HOLIDAY_YEAR:
        raise LeaveError(f"Please check the year of that date. It must be between {EARLIEST_HOLIDAY_YEAR} and {LATEST_HOLIDAY_YEAR}.")


def holiday_exists_message(existing_holiday):
    return f"{existing_holiday['holiday_date']} already has a holiday ({existing_holiday['name']}). Edit that one instead."


def add_holiday(admin, holiday_date, name_text):
    """Add one company holiday. A weekend date is allowed. Leave already approved around the date is left as it is."""
    require_superadmin(admin)
    check_holiday_date(holiday_date)
    name = clean_holiday_name(name_text)
    existing_holiday = attendance_store.get_holiday(holiday_date.isoformat())
    if existing_holiday is not None:
        raise LeaveError(holiday_exists_message(existing_holiday), 409)
    try:
        saved = attendance_store.insert_holiday({"holiday_date": holiday_date.isoformat(), "name": name})
    except attendance_store.AttendanceConflictError:
        # Someone added the same day between the check above and the save.
        raise LeaveError(f"{holiday_date.isoformat()} already has a holiday. Edit that one instead.", 409)
    record_company_audit_entry(admin, "holiday_added", {"holiday_date": saved["holiday_date"], "name": saved["name"]})
    return {"message": f"{saved['name']} was added on {saved['holiday_date']}.", "holiday": {"holiday_date": str(saved["holiday_date"]), "name": saved["name"]}}


def edit_holiday(admin, current_date, new_date, name_text):
    """Change the day and/or the name of the holiday that is now on current_date."""
    require_superadmin(admin)
    check_holiday_date(new_date)
    name = clean_holiday_name(name_text)
    current_holiday = attendance_store.get_holiday(current_date.isoformat())
    if current_holiday is None:
        raise LeaveError("There is no holiday on that day. It may have been removed already.", 404)
    if new_date == current_date and name == current_holiday["name"]:
        return {"message": "Nothing was changed.", "holiday": {"holiday_date": str(current_holiday["holiday_date"]), "name": current_holiday["name"]}}
    if new_date != current_date:
        holiday_on_new_date = attendance_store.get_holiday(new_date.isoformat())
        if holiday_on_new_date is not None:
            raise LeaveError(holiday_exists_message(holiday_on_new_date), 409)
    try:
        saved = attendance_store.update_holiday(current_date.isoformat(), {"holiday_date": new_date.isoformat(), "name": name})
    except attendance_store.AttendanceConflictError:
        raise LeaveError(f"{new_date.isoformat()} already has a holiday. Edit that one instead.", 409)
    if saved is None:
        raise LeaveError("There is no holiday on that day. It may have been removed already.", 404)
    record_company_audit_entry(admin, "holiday_edited", {
        "from_date": str(current_holiday["holiday_date"]), "from_name": current_holiday["name"],
        "to_date": str(saved["holiday_date"]), "to_name": saved["name"],
    })
    return {"message": f"{saved['name']} is now on {saved['holiday_date']}.", "holiday": {"holiday_date": str(saved["holiday_date"]), "name": saved["name"]}}


def remove_holiday(admin, holiday_date):
    """Remove one company holiday."""
    require_superadmin(admin)
    removed = attendance_store.delete_holiday(holiday_date.isoformat())
    if removed is None:
        raise LeaveError("There is no holiday on that day. It may have been removed already.", 404)
    record_company_audit_entry(admin, "holiday_removed", {"holiday_date": str(removed["holiday_date"]), "name": removed["name"]})
    return {"message": f"{removed['name']} on {removed['holiday_date']} was removed."}


# ------------------------------------------------------------------ the employee report
# One line per employee for a period: attendance, leave taken, late check-ins and early leaves.
MAXIMUM_REPORT_DAYS = 366        # the longest period one report may cover


def parse_report_period(start_date, end_date):
    """The first and last day of the report. Nothing given means the 1st of this month up to today.
    The future has no attendance yet, so an end date after today is cut back to today."""
    today = attendance_service.get_today()
    last_day = min(end_date or today, today)
    first_day = start_date or last_day.replace(day=1)
    if first_day > last_day:
        raise AttendanceError("The start date must be on or before the end date, and it cannot be in the future.")
    if (last_day - first_day).days + 1 > MAXIMUM_REPORT_DAYS:
        raise AttendanceError(f"Please choose a period of at most {MAXIMUM_REPORT_DAYS} days.")
    return first_day, last_day


def is_working_day(day, holidays):
    """Monday to Friday and not a company holiday. holidays looks like {"2026-12-25": "Christmas"}."""
    return day.weekday() < 5 and day.isoformat() not in holidays


def count_working_days(first_day, last_day, holidays):
    working_days = 0
    day = first_day
    while day <= last_day:
        if is_working_day(day, holidays):
            working_days += 1
        day += timedelta(days=1)
    return working_days


def count_leave_days_inside(leave_row, first_day, last_day, holidays, leave_types):
    """How many days of one approved leave fall inside the period.

    A leave that is fully inside costs what it cost when it was applied (its saved days, so a half day stays 0.5).
    A leave that starts before or ends after the period is cut at the edges, and the part inside is counted
    the way its leave type counts days: working days (no weekend, no holiday) or every calendar day.
    """
    leave_start = date.fromisoformat(leave_row["start_date"])
    leave_end = date.fromisoformat(leave_row["end_date"])
    inside_start, inside_end = max(leave_start, first_day), min(leave_end, last_day)
    if inside_start > inside_end:
        return 0.0
    if (inside_start, inside_end) == (leave_start, leave_end):
        return float(leave_row["days"])
    count_mode = leave_types.get(leave_row["leave_type"], {}).get("count_mode", "working_days")
    days_inside = 0
    day = inside_start
    while day <= inside_end:
        if count_mode == "calendar_days" or is_working_day(day, holidays):
            days_inside += 1
        day += timedelta(days=1)
    return float(days_inside)


def count_wfh_days_inside(wfh_row, first_day, last_day, holidays):
    """How many days of one approved work from home fall inside the period. Fully inside: what it cost when it was
    applied (a half day stays 0.5). Cut at an edge: the working days (no weekend, no holiday) that are inside."""
    wfh_start = date.fromisoformat(wfh_row["start_date"])
    wfh_end = date.fromisoformat(wfh_row["end_date"])
    inside_start, inside_end = max(wfh_start, first_day), min(wfh_end, last_day)
    if inside_start > inside_end:
        return 0.0
    if (inside_start, inside_end) == (wfh_start, wfh_end):
        return float(wfh_row["days"])
    return float(count_working_days(inside_start, inside_end, holidays))


def is_late_check_in(day_entry, settings):
    """Checked in after the late time (10:15). It is worked out from the real check-in time, so the report
    always follows the current setting, also for days saved while the late time was still 10:45."""
    return bool(day_entry["check_in_at"]) and attendance_service.to_local(day_entry["check_in_at"]).time() > settings["late_after"]


def is_early_leave(day_entry, settings):
    """Checked out before the end of office hours (7 PM) on the same day. Any check-out before 7 PM counts, a half day too."""
    if not day_entry["check_out_at"]:
        return False
    check_out_moment = attendance_service.to_local(day_entry["check_out_at"])
    return check_out_moment.date().isoformat() == day_entry["date"] and check_out_moment.time() < settings["office_end"]


def build_report_row(person, day_entries, approved_leaves, approved_wfh, holidays, leave_types, first_day, last_day, settings):
    """The report line of one employee. day_entries has one entry per calendar day of the period.
    Work from home (approved_wfh) is not leave taken: it has its own column and counts as a working day."""
    summary = attendance_service.build_summary(day_entries)
    leave_days_by_type = {}
    for leave_row in approved_leaves:
        if leave_row["employee_id"] != person["id"]:
            continue
        days_inside = count_leave_days_inside(leave_row, first_day, last_day, holidays, leave_types)
        if days_inside > 0:
            leave_days_by_type[leave_row["leave_type"]] = leave_days_by_type.get(leave_row["leave_type"], 0.0) + days_inside
    wfh_days = sum(count_wfh_days_inside(wfh_row, first_day, last_day, holidays)
                   for wfh_row in approved_wfh if wfh_row["employee_id"] == person["id"])
    return {
        "emp_id": person["emp_id"], "full_name": person["full_name"], "dept": person.get("dept"),
        "present_days": summary["present"], "half_days": summary["half_day"], "absent_days": summary["absent"],
        "no_check_out_days": summary["incomplete"], "wfh_days": wfh_days,
        "leave_days": leave_days_by_type, "leave_days_total": sum(leave_days_by_type.values()),
        "late_check_ins": sum(1 for day_entry in day_entries if is_late_check_in(day_entry, settings)),
        "early_leaves": sum(1 for day_entry in day_entries if is_early_leave(day_entry, settings)),
        "worked_minutes": summary["worked_minutes"],
    }


def get_employee_report(admin, start_date, end_date):
    """Every employee who has attendance, over one period. The CEO, the CTO and the super admin have none, so they are not listed."""
    require_superadmin(admin)
    first_day, last_day = parse_report_period(start_date, end_date)
    settings = attendance_service.read_settings()
    people = [person for person in attendance_store.list_people()
              if person.get("role") != "superadmin" and attendance_service.get_access_level(person) is not None]
    calendar_data = attendance_service.load_calendar_data([person["id"] for person in people], first_day, last_day)
    _attendance_rows, holidays, approved_leaves, approved_wfh, leave_types = calendar_data

    today = attendance_service.get_today()
    employee_rows = [build_report_row(person, attendance_service.build_entries_for_person(person["id"], first_day, last_day, calendar_data, today),
                                      approved_leaves, approved_wfh, holidays, leave_types, first_day, last_day, settings)
                     for person in people]

    # One column per leave type (work from home is not leave: it has its own column). A type that was switched off but still has leave in the period is kept too.
    leave_type_names = {code: leave_type["name"] for code, leave_type in leave_types.items()}
    for employee_row in employee_rows:
        for code in employee_row["leave_days"]:
            leave_type_names.setdefault(code, code)
    return {
        "start_date": first_day.isoformat(), "end_date": last_day.isoformat(),
        "working_days": count_working_days(first_day, last_day, holidays),
        "late_after": settings["late_after"].strftime("%H:%M"), "office_end": settings["office_end"].strftime("%H:%M"),
        "leave_types": [{"code": code, "name": name} for code, name in leave_type_names.items()],
        "employees": employee_rows,
    }
