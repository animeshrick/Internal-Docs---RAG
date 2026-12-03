"""
hr/wfh/service.py - Work From Home: its own requests, separate from leave.

Work from home is not time away from work: the person still works, only not from the office. So it has its own table
(sql/26_wfh_requests.sql) and its own endpoints (/wfh/...), and it never touches leave types or leave balances.

    - Anyone with attendance can ask for one day, a half day, or a few days in a row. Weekends and company holidays
      are not counted. There is no yearly limit, only a cap on how long one request may be.
    - The super admin decides every request, like leave. HR is treated like any other employee. Nobody decides their own.
    - The employee can cancel a request only while it is still pending.
    - An approved WFH day counts as a working day in the attendance calendar and the reports (hr/attendance/service.py),
      and check-in works from home that day.
"""
from datetime import date, timedelta

from app.hr.leave import service as leave_service
from app.hr.leave import store as leave_store
from app.hr.wfh import store as wfh_store

MAXIMUM_DAYS_PER_REQUEST = 5      # calendar days one request may cover (the same cap the old WFH leave type had)
APPLY_WFH_ACTION = "apply_wfh"    # a pending_actions.action_type: the chat asked "reply yes to confirm"
WFH_NAME = "Work From Home"


class WfhError(Exception):
    """A problem to show to the employee, with the HTTP status code to use on the website API."""

    def __init__(self, message, status_code=400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def describe_wfh(start_date, end_date, day_type, days):
    """One readable sentence for a WFH request, used in confirmation messages and lists."""
    return leave_service.describe_leave(WFH_NAME, start_date, end_date, day_type, days)


def describe_wfh_row(wfh_row):
    return describe_wfh(date.fromisoformat(wfh_row["start_date"]), date.fromisoformat(wfh_row["end_date"]),
                        wfh_row["day_type"], float(wfh_row["days"]))


def refuse_superadmin(person):
    """The super admin is an admin account only: it has no attendance, so no work from home of its own."""
    if person.get("role") == "superadmin":
        raise WfhError("The super admin has no work from home of its own.", 403)


# ------------------------------------------------------------------ checking a new request
def check_new_wfh(employee_row, start_date, end_date, day_type, skip_backdate_limit=False, person_label=None):
    """
    Check every rule and return the details to save, or raise WfhError with a message for the employee.
    Nothing is saved here. person_label is the employee's name when someone else (the super admin) applies for them.
    """
    who = person_label or "You"
    has = "has" if person_label else "have"
    if not employee_row or not employee_row["is_active"]:
        raise WfhError(f"{person_label}'s employee record is not active." if person_label else "Your employee record is not active.", 403)

    if day_type not in ("full", "half"):
        raise WfhError("The day type must be full or half.")
    if end_date < start_date:
        raise WfhError("The end date is before the start date.")
    if day_type == "half" and start_date != end_date:
        raise WfhError("A half day can only be for a single date.")

    today = leave_service.get_today()
    earliest_allowed_date = today - timedelta(days=leave_service.BACKDATE_LIMIT_DAYS)
    if not skip_backdate_limit and start_date < earliest_allowed_date:
        raise WfhError(f"You can apply for past dates only up to {leave_service.BACKDATE_LIMIT_DAYS} days back. "
                       f"The earliest date allowed today is {leave_service.format_date(earliest_allowed_date)}.")

    if (end_date - start_date).days + 1 > MAXIMUM_DAYS_PER_REQUEST:
        raise WfhError(f"One request can cover at most {MAXIMUM_DAYS_PER_REQUEST} consecutive days. Please split it into two requests.")

    days = leave_store.count_leave_days(start_date, end_date, day_type, "working_days")
    if days <= 0:
        raise WfhError("Those dates fall on a weekend or a company holiday, so no work from home is needed.")

    overlapping = wfh_store.find_overlapping_requests(employee_row["id"], start_date, end_date)
    if overlapping:
        first = overlapping[0]
        raise WfhError(f"{who} already {has} a {first['status']} work from home request from "
                       f"{first['start_date']} to {first['end_date']} that overlaps these dates.")
    overlapping_leave = leave_store.find_overlapping_requests(employee_row["id"], start_date, end_date)
    if overlapping_leave:
        first = overlapping_leave[0]
        raise WfhError(f"{who} already {has} a {first['status']} {first['leave_type']} leave from "
                       f"{first['start_date']} to {first['end_date']} that overlaps these dates.")

    return {"start_date": start_date.isoformat(), "end_date": end_date.isoformat(), "day_type": day_type, "days": days}


def save_wfh_request(employee_row, details, reason=None, extra_fields=None):
    """Save an already-checked request as a pending one. extra_fields is for the super admin saving it already approved."""
    try:
        saved_row = wfh_store.insert_request({
            "employee_id": employee_row["id"],
            "start_date": details["start_date"],
            "end_date": details["end_date"],
            "day_type": details["day_type"],
            "days": details["days"],
            "reason": reason,
            **(extra_fields or {}),
        })
    except wfh_store.WfhOverlapError:
        raise WfhError("You already have another work from home request on these dates.", 409)
    return {"wfh": saved_row, "approver_name": leave_service.find_approver_name(employee_row, None)}


def apply_on_website(employee_row, start_date, end_date, day_type, reason):
    """The website form: pressing Submit is the confirmation."""
    details = check_new_wfh(employee_row, start_date, end_date or start_date, day_type)
    return save_wfh_request(employee_row, details, reason)


def run_confirmed_action(employee_row, action):
    """The chat asked "reply yes to confirm" and the employee said yes. The rules are checked again, because time has passed."""
    payload = action["payload"]
    details = check_new_wfh(employee_row, date.fromisoformat(payload["start_date"]), date.fromisoformat(payload["end_date"]), payload["day_type"])
    result = save_wfh_request(employee_row, details, reason=payload.get("reason"))
    description = describe_wfh(date.fromisoformat(details["start_date"]), date.fromisoformat(details["end_date"]), details["day_type"], details["days"])
    return f"Done. Your request #{result['wfh']['id']} for {description} was sent to {result['approver_name']} for approval."


# ------------------------------------------------------------------ my requests and cancelling
def list_my_requests(employee_row_id, status=None):
    """The person's own requests, newest first, with a readable description and who decided each."""
    rows = wfh_store.list_requests(employee_row_id, status)
    deciders = leave_store.get_employees_by_ids([row["approver_id"] for row in rows if row.get("approver_id")])
    return [dict(row, description=describe_wfh_row(row), decided_by_name=(deciders.get(row.get("approver_id")) or {}).get("full_name"))
            for row in rows]


def check_cancellable(employee_row, wfh_id):
    """Return the request if this employee may cancel it. Only a still-pending request qualifies - once the super
    admin has approved (or rejected) it, only the super admin can change it."""
    wfh_row = wfh_store.get_request(wfh_id)
    if wfh_row is None or wfh_row["employee_id"] != employee_row["id"]:
        raise WfhError("I could not find that request in your work from home requests.", 404)
    if wfh_row["status"] == "pending":
        return wfh_row
    raise WfhError(f"A {wfh_row['status']} request cannot be cancelled. Once the super admin has decided it, only the super admin can change it.")


def cancel_wfh(employee_row, wfh_id):
    wfh_row = check_cancellable(employee_row, wfh_id)
    updated_row = wfh_store.update_request(wfh_id, {"status": "cancelled", "decided_at": leave_service.get_now().isoformat()},
                                           expected_status=wfh_row["status"])
    if updated_row is None:
        raise WfhError("That request was just changed by someone else. Please check your requests again.", 409)
    return updated_row


# ------------------------------------------------------------------ deciding (super admin only)
def can_decide(approver, wfh_row):
    """Only the super admin decides, never on their own request (moot: the super admin has none)."""
    if wfh_row["employee_id"] == approver["employee_id"]:
        return False
    return approver["role"] == "superadmin"


def list_approvals(approver):
    """Pending requests this person may decide, with the employee's name. Only the super admin decides, so everyone else gets []."""
    if approver["role"] != "superadmin":
        return []
    pending_rows = wfh_store.list_pending_requests()
    employees = leave_store.get_employees_by_ids([row["employee_id"] for row in pending_rows])
    approvals = []
    for wfh_row in pending_rows:
        requester = employees.get(wfh_row["employee_id"], {})
        if not can_decide(approver, wfh_row):
            continue
        approvals.append({
            "id": wfh_row["id"],
            "emp_id": requester.get("emp_id"),
            "full_name": requester.get("full_name"),
            "description": describe_wfh_row(wfh_row),
            "reason": wfh_row["reason"],
            "requested_at": wfh_row["created_at"],
        })
    return approvals


def decide_wfh(approver, wfh_id, decision, note=None):
    """decision is "approved" or "rejected". Returns the updated row."""
    wfh_row = wfh_store.get_request(wfh_id)
    if wfh_row is None:
        raise WfhError("Work from home request not found.", 404)
    if wfh_row["status"] != "pending":
        raise WfhError(f"This request is already {wfh_row['status']}.", 409)
    if wfh_row["employee_id"] == approver["employee_id"]:
        raise WfhError("You cannot approve or reject your own request.", 403)
    if not can_decide(approver, wfh_row):
        raise WfhError("Only the super admin can decide this request.", 403)
    if decision == "rejected" and not (note or "").strip():
        raise WfhError("Please write the reason for rejecting this request.", 400)

    updated_row = wfh_store.update_request(
        wfh_id,
        {"status": decision, "approver_id": approver["employee_id"], "decided_at": leave_service.get_now().isoformat(), "decision_note": note},
        expected_status="pending",
    )
    if updated_row is None:
        raise WfhError("This request was just decided by someone else.", 409)
    return updated_row
