"""
hr/people/store.py - finds an employee from what HR typed (an id, a name) with all the details the HR assistant may show.
Only database access is here. Who may see whom is decided in service.py next to it.
"""
import re

from app.core.supabase import flatten_role, read_rows

PROFILE_COLUMNS = ("id,emp_id,full_name,email,phone,dept,dob,doj,gender,manager_id,is_active,is_confidential,"
                   "full_current_address,emergency_ph_no,image,employee_auth(role)")
# The profile page falls back to the job title (job_summary) when there is no department, so only that read asks for it.
OWN_PROFILE_COLUMNS = PROFILE_COLUMNS + ",job_summary"


def build_emp_id_variants(text):
    """EMP-1004, EMP1004 and emp-1004 all mean the same employee, so try the spellings people use."""
    match = re.fullmatch(r"([A-Za-z]+)[-_ ]?(\d+)", text.strip())
    if not match:
        return [text.strip()]
    letters, digits = match.group(1).upper(), match.group(2)
    return [f"{letters}-{digits}", f"{letters}{digits}"]


def find_employee(person_text):
    """Returns one employee row (with "role"), or None when there is no match or more than one."""
    text = (person_text or "").strip().replace("*", "")
    if not text:
        return None
    id_list = ",".join(f'"{variant}"' for variant in build_emp_id_variants(text))
    for column, filter_value in (("emp_id", f"in.({id_list})"), ("full_name", f"ilike.{text}")):
        rows = read_rows("employee", {"select": PROFILE_COLUMNS, column: filter_value, "limit": 2}, "Finding the employee")
        if len(rows) == 1:
            return flatten_role(rows[0])
    return None


def get_profile(employee_id):
    rows = read_rows("employee", {"select": OWN_PROFILE_COLUMNS, "id": f"eq.{employee_id}", "limit": 1}, "Reading the employee")
    return flatten_role(rows[0]) if rows else None


def list_dates_of_active_employees():
    """Name, department, birthday and joining date of every active employee (for the birthday and anniversary wishes on the home page)."""
    rows = read_rows("employee", {"select": "id,emp_id,full_name,dept,dob,doj,is_confidential,employee_auth(role)", "is_active": "eq.true",
                                  "order": "full_name.asc"}, "Reading the employees")
    return [flatten_role(row) for row in rows]


def list_active_people():
    """Every active employee's id, name, department and role - for the "message this person"
    picker and for attaching names to a conversation list. No sensitive fields (no dob/doj/salary/
    phone/address)."""
    rows = read_rows("employee", {"select": "id,emp_id,full_name,dept,employee_auth(role)", "is_active": "eq.true",
                                  "order": "full_name.asc"}, "Reading the employees")
    return [flatten_role(row) for row in rows]
