"""
hr/reports/service.py - the twice-daily WhatsApp HR report (attendance + leave + WFH for the day),
and the list of numbers it goes to.

Rules:
    - Only the super admin manages the number list (add, edit, switch off or on, remove), capped at MAXIMUM_NUMBERS.
      A number that is switched off keeps its place on the list (and counts toward the cap) but is not sent the report.
    - The report is built for one day (today, India time, unless a day is given) from the same
      attendance/leave data the team attendance page already computes - nothing new is worked out
      here that the rest of the app doesn't already know how to work out.
    - Sending goes through AiSensy (see aisensy.py next to this file). One number AiSensy refuses
      does not stop the others - send_daily_report() tries every number and reports what happened
      to each.
"""
import logging

from app.hr.attendance import service as attendance_service
from app.hr.attendance import store as attendance_store
from app.hr.leave import service as leave_service
from app.hr.reports import aisensy
from app.hr.reports import store as reports_store
from app.core.logs import ERROR_LOG, write_log

MAXIMUM_NUMBERS = 10
MINIMUM_PHONE_DIGITS = 10
MAXIMUM_PHONE_DIGITS = 15


class ReportError(Exception):
    """A message for the super admin (for example: too many numbers already)."""

    def __init__(self, message, status_code=400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def require_superadmin(admin):
    if admin.get("role") != "superadmin":
        raise ReportError("Only the super admin can do this.", 403)


def normalize_phone_number(phone_number):
    """Strip spaces/dashes and keep a leading "+". Needs 10-15 digits, like a WhatsApp number
    with its country code (for example +919876543210)."""
    cleaned = "".join(character for character in (phone_number or "").strip() if character.isdigit() or character == "+")
    digits = cleaned.lstrip("+")
    if not digits.isdigit() or not (MINIMUM_PHONE_DIGITS <= len(digits) <= MAXIMUM_PHONE_DIGITS):
        raise ReportError("That does not look like a WhatsApp number. Include the country code, for example +919876543210.")
    return f"+{digits}"


# ------------------------------------------------------------------ managing the number list
def list_numbers(admin):
    require_superadmin(admin)
    return reports_store.list_numbers()


def add_number(admin, label, phone_number):
    require_superadmin(admin)
    label = (label or "").strip()
    if not label:
        raise ReportError("Please give this number a label (whose number it is).")
    phone_number = normalize_phone_number(phone_number)
    if len(reports_store.list_numbers()) >= MAXIMUM_NUMBERS:
        raise ReportError(f"There are already {MAXIMUM_NUMBERS} numbers. Remove one before adding another.")
    saved = reports_store.insert_number(label, phone_number)
    if saved is None:
        raise ReportError("That number is already on the list.", 409)
    return saved


def edit_number(admin, number_id, label, phone_number):
    """Change the label and the phone number of one entry (the same rules as adding)."""
    require_superadmin(admin)
    label = (label or "").strip()
    if not label:
        raise ReportError("Please give this number a label (whose number it is).")
    phone_number = normalize_phone_number(phone_number)
    try:
        saved = reports_store.update_number(number_id, {"label": label, "phone_number": phone_number})
    except reports_store.NumberAlreadyExists:
        raise ReportError("That number is already on the list.", 409)
    if saved is None:
        raise ReportError("I could not find that number.", 404)
    return saved


def set_number_active(admin, number_id, is_active):
    """Switch one entry off (it keeps its place but gets no report) or back on."""
    require_superadmin(admin)
    saved = reports_store.update_number(number_id, {"is_active": bool(is_active)})
    if saved is None:
        raise ReportError("I could not find that number.", 404)
    return saved


def remove_number(admin, number_id):
    require_superadmin(admin)
    removed = reports_store.delete_number(number_id)
    if removed is None:
        raise ReportError("I could not find that number.", 404)
    return removed


# ------------------------------------------------------------------ building the report
def people_with_entries(for_date):
    """Everyone with attendance access, each paired with their day entry for one date (the same
    shape build_day_entry gives the team attendance page: status, is_late, note, ...). The super
    admin has no attendance of its own (get_access_level still returns a level for it, so it has
    to be excluded explicitly here - the same thing superadmin/service.py's list_employees does)."""
    people = [person for person in attendance_store.list_people()
             if person.get("role") != "superadmin" and attendance_service.get_access_level(person) is not None]
    employee_ids = [person["id"] for person in people]
    data = attendance_service.load_calendar_data(employee_ids, for_date, for_date)
    return [(person, attendance_service.build_entries_for_person(person["id"], for_date, for_date, data, for_date)[0])
            for person in people]


def day_off_note(for_date):
    """Why nobody is expected in today, company-wide - a weekend or a company holiday - or None
    on an ordinary working day."""
    if for_date.weekday() >= 5:
        return "Today is a weekend."
    holidays = attendance_store.list_holidays(for_date.isoformat(), for_date.isoformat())
    if holidays:
        return f"Today is a company holiday ({holidays[0]['name']})."
    return None


def build_daily_report_text(for_date=None):
    """The report text for one day: how many are present/late/absent, who is on leave or WFH, and
    everyone's check-in time. One body variable (the whole thing is {{1}} in the AiSensy template -
    see areas/hrms-whatsapp-report.md), so the length depends on headcount - fine for a small
    company, but a very large one may need to raise AiSensy's template length limit or split this
    into more than one message.

    Check-in times cover only people who can actually check in (HR/PM/employee/sales/finance - the
    same "tracked" group as the rest of the report). The CEO, the confidential CTO, and the super
    admin have no attendance feature at all anywhere in this app (see the hierarchy note at the top
    of app/hr/attendance/service.py) - there is no check-in time to show for them, by design, not
    because this report leaves them out."""
    for_date = for_date or attendance_service.get_today()
    pairs = people_with_entries(for_date)

    present = [person for person, entry in pairs if entry["status"] in ("present", "half_day", "checked_in")]
    late = [person for person, entry in pairs if entry["is_late"]]
    absent = [person for person, entry in pairs if entry["status"] in ("absent", "not_checked_in")]
    on_leave = [(person, entry) for person, entry in pairs if entry["status"] == "on_leave"]
    wfh = [person for person, entry in pairs if entry["status"] == "wfh"]
    checked_in = [(person, entry) for person, entry in pairs if entry["check_in_at"]]

    # *word* is WhatsApp's own bold markdown (not Markdown, just WhatsApp's) - bolding each section
    # header is what actually makes this readable in the chat; everything else is plain text so the
    # message doesn't turn into a wall of bold.
    lines = [f"*Daily HR Report - {leave_service.format_date(for_date)}*"]
    note = day_off_note(for_date)
    if note:
        lines.append(note)
    lines.append("")
    lines.append(f"*Attendance ({len(pairs)} tracked)*")
    lines.append(f"Present: {len(present)}")
    lines.append("Late: " + (", ".join(person["full_name"] for person in late) if late else "none"))
    lines.append("Not checked in / absent: " + (", ".join(person["full_name"] for person in absent) if absent else "none"))
    lines.append("")
    lines.append(f"*On leave today ({len(on_leave)})*")
    lines.extend([f"- {person['full_name']} - {entry['note']}" for person, entry in on_leave] or ["- Nobody"])
    lines.append("")
    lines.append(f"*Work From Home today ({len(wfh)})*")
    lines.extend([f"- {person['full_name']}" for person in wfh] or ["- Nobody"])
    lines.append("")
    lines.append(f"*Check-in times ({len(checked_in)})*")
    lines.extend([f"- {person['full_name']} - {attendance_service.format_clock(entry['check_in_at'])}"
                  for person, entry in checked_in] or ["- Nobody has checked in yet"])
    # No closing "This is an automated report..." line here - that is the AiSensy template's own
    # static Footer field, outside {{1}}. Adding it here too would print it twice on every message.
    return "\n".join(lines)


def leave_description(person, entry):
    """"Casual Leave (full day)" (entry["note"], see attendance/service.py) reshaped into
    "Harry HR (Casual Leave, full day)" - the format the daily_hr_report_v2 template's {{6}}
    variable shows (see build_daily_report_fields)."""
    inline_note = entry["note"].replace(" (", ", ").rstrip(")")
    return f"{person['full_name']} ({inline_note})"


def build_daily_report_fields(for_date=None):
    """The report as 8 separate values, one per {{n}} variable in the daily_hr_report_v2 AiSensy
    template (see areas/hrms-whatsapp-report.md) - replaces the original single-block {{1}}
    design, which the account's AiSensy template no longer matches. Same underlying data as
    build_daily_report_text(), reshaped into AiSensy's templateParams list, in this exact order:
        1. date                              5. not checked in / absent (names, "none" if empty)
        2. attendance tracked count           6. on leave today (name + leave type + day, "Nobody")
        3. present count                      7. work from home today (names, "Nobody")
        4. late (names, "none" if empty)      8. check-in times (name + time, "Nobody has checked in yet")

    NOTE: day_off_note() (the weekend/company-holiday line) has no variable slot in this template
    and is not included here - the old single-block report showed it, this one currently does not.
    Flag to Debayan/Animesh if that still needs a home in the template.
    """
    for_date = for_date or attendance_service.get_today()
    pairs = people_with_entries(for_date)

    present = [person for person, entry in pairs if entry["status"] in ("present", "half_day", "checked_in")]
    late = [person for person, entry in pairs if entry["is_late"]]
    absent = [person for person, entry in pairs if entry["status"] in ("absent", "not_checked_in")]
    on_leave = [(person, entry) for person, entry in pairs if entry["status"] == "on_leave"]
    wfh = [person for person, entry in pairs if entry["status"] == "wfh"]
    checked_in = [(person, entry) for person, entry in pairs if entry["check_in_at"]]

    return [
        leave_service.format_date(for_date),
        str(len(pairs)),
        str(len(present)),
        ", ".join(person["full_name"] for person in late) if late else "none",
        ", ".join(person["full_name"] for person in absent) if absent else "none",
        ", ".join(leave_description(person, entry) for person, entry in on_leave) if on_leave else "Nobody",
        ", ".join(person["full_name"] for person in wfh) if wfh else "Nobody",
        ", ".join(f"{person['full_name']} {attendance_service.format_clock(entry['check_in_at'])}"
                  for person, entry in checked_in) if checked_in else "Nobody has checked in yet",
    ]


# ------------------------------------------------------------------ sending
def send_daily_report(for_date=None):
    """Build today's report and send it to every number that is switched on. One number's failure (for
    example AiSensy refusing it) never stops the others. Returns one result per number that was tried."""
    switched_on = [entry for entry in reports_store.list_numbers() if entry.get("is_active", True)]
    if not switched_on:
        return []
    report_fields = build_daily_report_fields(for_date)
    results = []
    for entry in switched_on:
        try:
            aisensy.send_report(entry["phone_number"], report_fields)
            results.append({"label": entry["label"], "phone_number": entry["phone_number"], "ok": True, "error": None})
        except aisensy.AiSensyError as error:
            write_log(ERROR_LOG, f"WhatsApp HR report to {entry['label']} ({entry['phone_number']}) failed: {error}", log_level=logging.ERROR)
            results.append({"label": entry["label"], "phone_number": entry["phone_number"], "ok": False, "error": str(error)})
    return results


def send_daily_report_now(admin, for_date=None):
    """The super admin's own "send now" button, mainly to test the AiSensy setup without waiting
    for 11am or 5pm."""
    require_superadmin(admin)
    return send_daily_report(for_date)
