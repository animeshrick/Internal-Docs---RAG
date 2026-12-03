"""
hr/wfh/store.py - reads and writes Work From Home requests in Supabase (the wfh_requests table, sql/26_wfh_requests.sql).

Same style as hr/leave/store.py: plain "requests" calls to PostgREST. This file only talks to the database.
The rules (how long, who can approve ...) are in service.py next to it.
"""
import requests

from app.core.supabase import REQUEST_TIMEOUT_SECONDS, build_headers, check_response, get_table_url, read_rows

WFH_TABLE_NAME = "wfh_requests"
DEFAULT_NUMBER_OF_REQUESTS_TO_LIST = 20


class WfhOverlapError(Exception):
    """The database refused a request because it overlaps another pending or approved request of the same person."""


def find_overlapping_requests(employee_id, start_date, end_date):
    return read_rows(WFH_TABLE_NAME, {
        "select": "id,start_date,end_date,status",
        "employee_id": f"eq.{employee_id}",
        "status": "in.(pending,approved)",
        "start_date": f"lte.{end_date.isoformat()}",
        "end_date": f"gte.{start_date.isoformat()}",
    }, "Checking overlapping WFH requests")


def insert_request(fields):
    """Save a new WFH request and return the saved row."""
    response = requests.post(get_table_url(WFH_TABLE_NAME), headers=build_headers({"Prefer": "return=representation"}),
                             json=fields, timeout=REQUEST_TIMEOUT_SECONDS)
    # 409 = the database exclusion rule: two requests for the same dates arrived together.
    if response.status_code == 409:
        raise WfhOverlapError()
    check_response(response, "Saving the WFH request")
    return response.json()[0]


def get_request(wfh_id):
    rows = read_rows(WFH_TABLE_NAME, {"select": "*", "id": f"eq.{wfh_id}", "limit": 1}, "Reading the WFH request")
    return rows[0] if rows else None


def list_requests(employee_id, status=None, limit=DEFAULT_NUMBER_OF_REQUESTS_TO_LIST):
    params = {"select": "*", "employee_id": f"eq.{employee_id}", "order": "start_date.desc", "limit": limit}
    if status:
        params["status"] = f"eq.{status}"
    return read_rows(WFH_TABLE_NAME, params, "Reading your WFH requests")


def list_pending_requests():
    """Every pending request, oldest first (only the super admin decides them)."""
    return read_rows(WFH_TABLE_NAME, {"select": "*", "status": "eq.pending", "order": "created_at.asc"}, "Reading pending WFH requests")


def update_request(wfh_id, fields, expected_status):
    """
    Change a request only if it still has the expected status.
    Returns the updated row, or None when someone else changed it first.
    """
    response = requests.patch(get_table_url(WFH_TABLE_NAME), headers=build_headers({"Prefer": "return=representation"}),
                              params={"id": f"eq.{wfh_id}", "status": f"eq.{expected_status}"},
                              json=fields, timeout=REQUEST_TIMEOUT_SECONDS)
    check_response(response, "Updating the WFH request")
    rows = response.json()
    return rows[0] if rows else None
