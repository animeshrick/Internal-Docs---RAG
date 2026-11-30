"""Tests for editing a WhatsApp report number and switching it off or on (app/hr/reports, sql/23).

Service and store level only. The HTTP endpoints are tested at the end of tests/test_reports.py.
"""
import pytest

from app.hr.reports import aisensy
from app.hr.reports import service as reports_service
from app.hr.reports import store as reports_store
from app.hr.reports.service import ReportError
from fakes_attendance import login_of

SUPERADMIN = login_of(8)
HR = login_of(1)


@pytest.fixture(autouse=True)
def supabase_settings(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_SECRET_KEY", "sb_secret_test")


@pytest.fixture
def numbers_db(monkeypatch):
    """An in-memory stand-in for the whatsapp_report_numbers table (the same shape as tests/test_reports.py)."""
    rows = []
    next_id = {"value": 0}

    def insert_number(label, phone_number):
        if any(row["phone_number"] == phone_number for row in rows):
            return None
        next_id["value"] += 1
        row = {"id": next_id["value"], "label": label, "phone_number": phone_number, "created_at": "2026-11-16T00:00:00Z", "is_active": True}
        rows.append(row)
        return dict(row)

    def update_number(number_id, fields):
        for row in rows:
            if row["id"] == number_id:
                if "phone_number" in fields and any(other is not row and other["phone_number"] == fields["phone_number"] for other in rows):
                    raise reports_store.NumberAlreadyExists()
                row.update(fields)
                return dict(row)
        return None

    monkeypatch.setattr(reports_store, "list_numbers", lambda: [dict(row) for row in rows])
    monkeypatch.setattr(reports_store, "insert_number", insert_number)
    monkeypatch.setattr(reports_store, "update_number", update_number)
    return rows


# ------------------------------------------------------------------ editing a number
def test_only_the_super_admin_may_edit_or_switch_a_number(numbers_db):
    saved = reports_service.add_number(SUPERADMIN, "Debayan", "+919876543210")
    with pytest.raises(ReportError, match="Only the super admin"):
        reports_service.edit_number(HR, saved["id"], "New", "+919999999999")
    with pytest.raises(ReportError, match="Only the super admin"):
        reports_service.set_number_active(HR, saved["id"], False)
    assert numbers_db[0]["label"] == "Debayan" and numbers_db[0]["is_active"] is True


def test_editing_changes_the_label_and_the_number_and_cleans_them(numbers_db):
    first = reports_service.add_number(SUPERADMIN, "Debayan", "+919876543210")
    other = reports_service.add_number(SUPERADMIN, "Priya", "+919999999999")
    reports_service.set_number_active(SUPERADMIN, first["id"], False)

    saved = reports_service.edit_number(SUPERADMIN, first["id"], "  Debayan Sen  ", "+91 91111 11111")
    assert saved["label"] == "Debayan Sen" and saved["phone_number"] == "+919111111111"
    assert saved["is_active"] is False                       # editing does not switch it back on
    assert [row["label"] for row in numbers_db] == ["Debayan Sen", "Priya"]
    assert numbers_db[1]["phone_number"] == other["phone_number"]   # the other entry is untouched


def test_editing_keeps_the_same_number_without_a_clash_with_itself(numbers_db):
    saved = reports_service.add_number(SUPERADMIN, "Debayan", "+919876543210")
    again = reports_service.edit_number(SUPERADMIN, saved["id"], "Debayan S", "+91 98765 43210")
    assert again["label"] == "Debayan S" and again["phone_number"] == "+919876543210"


def test_editing_needs_a_label_and_a_real_number(numbers_db):
    saved = reports_service.add_number(SUPERADMIN, "Debayan", "+919876543210")
    with pytest.raises(ReportError, match="label"):
        reports_service.edit_number(SUPERADMIN, saved["id"], "   ", "+919876543210")
    for bad in ("12345", "not a number", "++91"):
        with pytest.raises(ReportError, match="does not look like"):
            reports_service.edit_number(SUPERADMIN, saved["id"], "Debayan", bad)
    assert numbers_db[0]["label"] == "Debayan" and numbers_db[0]["phone_number"] == "+919876543210"


def test_editing_to_a_number_that_is_already_on_the_list_is_refused(numbers_db):
    reports_service.add_number(SUPERADMIN, "Debayan", "+919876543210")
    priya = reports_service.add_number(SUPERADMIN, "Priya", "+919999999999")
    with pytest.raises(ReportError, match="already on the list") as refused:
        reports_service.edit_number(SUPERADMIN, priya["id"], "Priya", "+919876543210")
    assert refused.value.status_code == 409
    assert numbers_db[1]["phone_number"] == "+919999999999"


def test_editing_a_number_that_does_not_exist(numbers_db):
    with pytest.raises(ReportError, match="could not find") as refused:
        reports_service.edit_number(SUPERADMIN, 99, "Debayan", "+919876543210")
    assert refused.value.status_code == 404


# ------------------------------------------------------------------ switching a number off and on
def test_a_new_number_is_switched_on(numbers_db):
    assert reports_service.add_number(SUPERADMIN, "Debayan", "+919876543210")["is_active"] is True


def test_switching_a_number_off_and_on(numbers_db):
    saved = reports_service.add_number(SUPERADMIN, "Debayan", "+919876543210")
    assert reports_service.set_number_active(SUPERADMIN, saved["id"], False)["is_active"] is False
    assert reports_service.list_numbers(SUPERADMIN)[0]["is_active"] is False
    assert reports_service.set_number_active(SUPERADMIN, saved["id"], True)["is_active"] is True
    assert reports_service.list_numbers(SUPERADMIN)[0]["is_active"] is True


def test_switching_a_number_that_does_not_exist(numbers_db):
    with pytest.raises(ReportError, match="could not find") as refused:
        reports_service.set_number_active(SUPERADMIN, 99, False)
    assert refused.value.status_code == 404


def test_a_switched_off_number_still_counts_toward_the_ten(numbers_db):
    for index in range(reports_service.MAXIMUM_NUMBERS):
        saved = reports_service.add_number(SUPERADMIN, f"Number {index}", f"+9198765432{index:02d}")
        reports_service.set_number_active(SUPERADMIN, saved["id"], False)
    with pytest.raises(ReportError, match="already 10 numbers"):
        reports_service.add_number(SUPERADMIN, "One too many", "+919999999999")


# ------------------------------------------------------------------ the report goes only to numbers that are on
def test_the_report_skips_a_switched_off_number(monkeypatch, numbers_db):
    on = reports_service.add_number(SUPERADMIN, "On", "+911111111111")
    off = reports_service.add_number(SUPERADMIN, "Off", "+922222222222")
    last = reports_service.add_number(SUPERADMIN, "Last", "+933333333333")
    reports_service.set_number_active(SUPERADMIN, off["id"], False)
    monkeypatch.setattr(reports_service, "build_daily_report_fields", lambda for_date=None: ["REPORT"] * 8)
    attempted = []
    monkeypatch.setattr(aisensy, "send_report", lambda number, fields: attempted.append(number) or {"ok": True})

    results = reports_service.send_daily_report()
    assert attempted == [on["phone_number"], last["phone_number"]]
    assert [result["label"] for result in results] == ["On", "Last"]       # no line for the one that is off

    reports_service.set_number_active(SUPERADMIN, off["id"], True)
    attempted.clear()
    assert len(reports_service.send_daily_report()) == 3 and attempted[1] == off["phone_number"]


def test_nothing_is_built_or_sent_when_every_number_is_off(monkeypatch, numbers_db):
    saved = reports_service.add_number(SUPERADMIN, "Debayan", "+919876543210")
    reports_service.set_number_active(SUPERADMIN, saved["id"], False)

    def must_not_run(*args, **kwargs):
        raise AssertionError("the report should not be built when nobody is switched on")

    monkeypatch.setattr(reports_service, "build_daily_report_fields", must_not_run)
    monkeypatch.setattr(aisensy, "send_report", must_not_run)
    assert reports_service.send_daily_report() == []
    assert reports_service.send_daily_report_now(SUPERADMIN) == []


def test_a_row_without_the_switch_column_counts_as_on(monkeypatch, numbers_db):
    """A server that runs before sql/23 has been run: the rows have no is_active at all."""
    numbers_db.append({"id": 1, "label": "Old row", "phone_number": "+911111111111", "created_at": "x"})
    monkeypatch.setattr(reports_service, "build_daily_report_fields", lambda for_date=None: ["REPORT"] * 8)
    attempted = []
    monkeypatch.setattr(aisensy, "send_report", lambda number, fields: attempted.append(number) or {"ok": True})
    assert len(reports_service.send_daily_report()) == 1 and attempted == ["+911111111111"]


# ------------------------------------------------------------------ the store
def test_the_store_fills_in_the_switch_when_the_column_is_missing(monkeypatch):
    asked = {}

    def fake_read_rows(table, params, what):
        asked.update(table=table, params=params)
        return [{"id": 1, "label": "A", "phone_number": "+911111111111"}, {"id": 2, "label": "B", "phone_number": "+922222222222", "is_active": False},
                {"id": 3, "label": "C", "phone_number": "+933333333333", "is_active": True}]

    monkeypatch.setattr(reports_store, "read_rows", fake_read_rows)
    assert [row["is_active"] for row in reports_store.list_numbers()] == [True, False, True]
    assert asked["params"]["select"] == "*"                     # not a fixed column list, so a missing column cannot break the read


def test_the_store_update_sends_one_patch_and_returns_the_row(monkeypatch):
    sent = {}

    class Reply:
        status_code = 200
        text = ""

        def json(self):
            return [{"id": 5, "label": "B", "phone_number": "+922222222222", "is_active": False}]

    def fake_patch(url, headers=None, params=None, json=None, timeout=None):
        sent.update(url=url, params=params, json=json)
        return Reply()

    monkeypatch.setattr(reports_store.requests, "patch", fake_patch)
    monkeypatch.setattr(reports_store, "check_response", lambda response, what: None)
    saved = reports_store.update_number(5, {"is_active": False})
    assert saved["is_active"] is False
    assert sent["params"] == {"id": "eq.5"} and sent["json"] == {"is_active": False} and sent["url"].endswith("/whatsapp_report_numbers")


def test_the_store_update_reports_a_duplicate_and_a_missing_row(monkeypatch):
    class Reply:
        def __init__(self, status_code, rows):
            self.status_code, self._rows, self.text = status_code, rows, ""

        def json(self):
            return self._rows

    monkeypatch.setattr(reports_store, "check_response", lambda response, what: None)
    monkeypatch.setattr(reports_store.requests, "patch", lambda *args, **kwargs: Reply(409, []))
    with pytest.raises(reports_store.NumberAlreadyExists):
        reports_store.update_number(5, {"phone_number": "+911111111111"})
    monkeypatch.setattr(reports_store.requests, "patch", lambda *args, **kwargs: Reply(200, []))
    assert reports_store.update_number(5, {"label": "X"}) is None
