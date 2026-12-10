"""Tests for the device a check-in / check-out came from: the reader of the headers (app/hr/attendance/device.py),
what the attendance service saves, and the two web routes. The database is the in-memory FakeAttendanceDatabase."""
import json

import pytest
from fastapi.testclient import TestClient

from app import main
from app.hr.attendance import device as attendance_device
from app.hr.attendance import service
from fakes_attendance import FakeAttendanceDatabase, india, login_of

EMPLOYEE = login_of(3)
LOCAL_IP = "203.0.113.7"

PIXEL_CHROME = "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36"
SAMSUNG_INTERNET = "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) SamsungBrowser/25.0 Chrome/121.0.0.0 Mobile Safari/537.36"
FIREFOX_ANDROID = "Mozilla/5.0 (Android 14; Mobile; rv:133.0) Gecko/133.0 Firefox/133.0"
IPHONE_SAFARI = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1"
IPHONE_CHROME = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) CriOS/131.0.6778.73 Mobile/15E148 Safari/604.1"
WINDOWS_CHROME = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
WINDOWS_EDGE = WINDOWS_CHROME + " Edg/131.0.0.0"
MAC_SAFARI = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Safari/605.1.15"
LINUX_FIREFOX = "Mozilla/5.0 (X11; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0"


# ------------------------------------------------------------------ the reader of the headers
@pytest.mark.parametrize("user_agent, device_type, operating_system, browser, browser_version, is_mobile", [
    (PIXEL_CHROME, "android", "Android", "Chrome", "131", True),
    (SAMSUNG_INTERNET, "android", "Android", "Samsung Internet", "25", True),
    (FIREFOX_ANDROID, "android", "Android", "Firefox", "133", True),
    (IPHONE_SAFARI, "ios", "iOS", "Safari", "17", True),
    (IPHONE_CHROME, "ios", "iOS", "Chrome", "131", True),
    (WINDOWS_CHROME, "web", "Windows", "Chrome", "131", False),
    (WINDOWS_EDGE, "web", "Windows", "Edge", "131", False),
    (MAC_SAFARI, "web", "macOS", "Safari", "17", False),
    (LINUX_FIREFOX, "web", "Linux", "Firefox", "133", False),
])
def test_the_user_agent_gives_the_type_system_and_browser(user_agent, device_type, operating_system, browser, browser_version, is_mobile):
    info = attendance_device.read_device_info({"user-agent": user_agent})
    assert (info["type"], info["os"], info["browser"], info["browser_version"], info["is_mobile"]) == \
        (device_type, operating_system, browser, browser_version, is_mobile)
    assert info["v"] == attendance_device.DEVICE_INFO_VERSION and info["user_agent"] == user_agent
    assert "hints" not in info                                # no client hints were sent, so the key is left out


def test_no_user_agent_at_all_is_unknown():
    info = attendance_device.read_device_info({})
    assert info["type"] == "unknown" and info["user_agent"] == ""
    assert info["os"] is None and info["browser"] is None and info["is_mobile"] is None


def test_an_unrecognised_user_agent_counts_as_web_and_keeps_the_raw_text():
    info = attendance_device.read_device_info({"user-agent": "curl/8.5.0"})
    assert info["type"] == "web" and info["os"] is None and info["browser"] is None
    assert info["user_agent"] == "curl/8.5.0"


def test_the_client_hints_are_kept_and_the_mobile_hint_wins():
    headers = {"user-agent": WINDOWS_CHROME, "sec-ch-ua-mobile": "?1", "sec-ch-ua-platform": '"Windows"',
               "sec-ch-ua": '"Chromium";v="131", "Not_A Brand";v="24"'}
    info = attendance_device.read_device_info(headers)
    assert info["is_mobile"] is True                          # the hint is more direct than the "Mobi" word in the User-Agent
    assert info["hints"] == {"mobile": "?1", "platform": '"Windows"', "ua": '"Chromium";v="131", "Not_A Brand";v="24"'}


def test_the_platform_hint_is_used_when_the_user_agent_says_nothing():
    info = attendance_device.read_device_info({"user-agent": "Mozilla/5.0 (compatible)", "sec-ch-ua-platform": '"Android"'})
    assert info["type"] == "android" and info["os"] == "Android"


def test_very_long_headers_are_cut_and_the_result_is_plain_json():
    info = attendance_device.read_device_info({"user-agent": "Mozilla/5.0 " + "x" * 5000, "sec-ch-ua": "y" * 5000})
    assert len(info["user_agent"]) == attendance_device.MAXIMUM_USER_AGENT_LENGTH
    assert len(info["hints"]["ua"]) == attendance_device.MAXIMUM_HINT_LENGTH
    assert json.loads(json.dumps(info)) == info               # it is saved in a jsonb column, so it must survive JSON


# ------------------------------------------------------------------ what the service saves
@pytest.fixture
def database(monkeypatch):
    return FakeAttendanceDatabase().install(monkeypatch)


def device_of(user_agent):
    return attendance_device.read_device_info({"user-agent": user_agent})


def test_the_check_in_and_the_check_out_each_keep_their_own_device(database):
    database.set_time("10:05")
    service.check_in(EMPLOYEE, LOCAL_IP, device=device_of(PIXEL_CHROME))
    row = database.get_attendance(3, "2026-11-12")
    assert row["check_in_device"]["type"] == "android" and "check_out_device" not in row
    database.set_time("19:05")
    service.check_out(EMPLOYEE, LOCAL_IP, device=device_of(WINDOWS_CHROME))
    row = database.get_attendance(3, "2026-11-12")
    assert row["check_in_device"]["type"] == "android" and row["check_out_device"]["type"] == "web"


def test_without_a_device_the_columns_are_not_touched(database):
    database.set_time("10:05")
    service.check_in(EMPLOYEE, LOCAL_IP)
    database.set_time("19:05")
    service.check_out(EMPLOYEE, LOCAL_IP)
    row = database.get_attendance(3, "2026-11-12")
    assert "check_in_device" not in row and "check_out_device" not in row


def test_a_correction_never_touches_the_device(database):
    database.set_time("10:05")
    service.check_in(EMPLOYEE, LOCAL_IP, device=device_of(IPHONE_SAFARI))
    saved = service.write_day(3, "2026-11-12", None, india("2026-11-12", "19:10"), "correction", service.read_settings())
    row = database.get_attendance(3, "2026-11-12")
    assert "check_in_device" not in saved and "check_out_device" not in saved
    assert row["check_in_device"]["type"] == "ios" and "check_out_device" not in row      # a corrected time was not made from a device


def test_a_day_made_by_a_correction_has_no_device(database):
    service.write_day(3, "2026-11-11", india("2026-11-11", "10:10"), india("2026-11-11", "19:20"), "correction", service.read_settings())
    row = database.get_attendance(3, "2026-11-11")
    assert "check_in_device" not in row and "check_out_device" not in row


def test_the_today_screen_does_not_show_the_device(database):
    database.set_time("10:05")
    service.check_in(EMPLOYEE, LOCAL_IP, device=device_of(PIXEL_CHROME))
    assert not any("device" in key for key in service.get_today_state(EMPLOYEE))


# ------------------------------------------------------------------ the web routes
client = TestClient(main.app)
HEADERS = {"Authorization": "Bearer any-token"}
TODAY_STATE = {"work_date": "2026-11-12", "status": "checked_in", "is_late": False, "is_early_leave": False,
               "check_in_reason": None, "can_check_in": False, "can_check_out": True,
               "office_start": "10:00", "office_end": "19:00", "late_after": "10:15", "network_check_enabled": False}


@pytest.fixture
def devices(monkeypatch):
    seen = []
    employee = {"employee_id": 3, "emp_id": "EMP003", "full_name": "Test", "dept": "IT", "role": "employee",
                "must_change_password": False, "has_government_id": True}
    monkeypatch.setattr(main.auth, "load_employee_from_token", lambda token: employee)
    monkeypatch.setattr(service, "check_in", lambda who, ip, reason=None, device=None: seen.append(("in", device)) or TODAY_STATE)
    monkeypatch.setattr(service, "check_out", lambda who, ip, reason=None, device=None: seen.append(("out", device)) or TODAY_STATE)
    return seen


@pytest.mark.parametrize("path, action", [("/attendance/check-in", "in"), ("/attendance/check-out", "out")])
def test_the_headers_of_the_request_reach_the_service(devices, path, action):
    headers = {**HEADERS, "User-Agent": PIXEL_CHROME, "Sec-CH-UA-Mobile": "?1", "Sec-CH-UA-Platform": '"Android"'}
    assert client.post(path, headers=headers).status_code == 200
    (seen_action, device), = devices
    assert seen_action == action
    assert device["type"] == "android" and device["browser"] == "Chrome" and device["hints"]["mobile"] == "?1"


@pytest.mark.parametrize("path", ["/attendance/check-in", "/attendance/check-out"])
def test_a_reason_in_the_body_and_the_device_come_together(devices, path):
    response = client.post(path, json={"reason": "Traffic"}, headers={**HEADERS, "User-Agent": WINDOWS_CHROME})
    assert response.status_code == 200 and devices[0][1]["type"] == "web"


@pytest.mark.parametrize("path", ["/attendance/check-in", "/attendance/check-out"])
def test_the_device_cannot_be_sent_in_the_body(devices, path):
    client.post(path, json={"reason": "x", "device": {"type": "ios"}}, headers={**HEADERS, "User-Agent": WINDOWS_CHROME})
    assert devices[0][1]["type"] == "web"                      # only the real headers count
