"""
FastAPI app for the HR policy chatbot.

Run from the project root:
    uvicorn app.main:app --reload

The request and response shapes live in app/api/requests.py and app/api/responses.py;
the input size limits in app/api/limits.py.

Then open http://127.0.0.1:8000/docs to try it in the browser.

Endpoints:
    GET  /health                          open to everyone
    GET  /version                         open to everyone: the git commit the running server started from (see deploy/deploy.sh)
    GET  /system/downtime                 open to everyone: which pages are down for planned maintenance,
                                          plus the emergency broadcast shown at the top of every page
    POST /login                           emp_id + password -> token
    POST /change-password                 any logged-in employee (also the first step with a temporary password)
    GET  /government-id                   my own government ID (Aadhaar / PAN), number masked
    POST /government-id/images            upload one side of my ID (?side=front or back, raw file in the body)
    POST /government-id                   submit my government ID once: Aadhaar (both sides) or PAN (front only)
    GET  /me                              who am I
    GET  /me/profile                      my own details
    GET  /holidays                        the company holiday list, in date order (everyone who is logged in)
    GET  /attendance/today                my check-in state for today
    POST /attendance/check-in             check in (office network only, when the network check is on); an optional
                                          {"reason"} is kept only when the person is late
    POST /attendance/check-out            check out; an optional {"reason"} is kept only when it is before office end
                                          (both also save the kind of device, read from the request headers, as JSON)
    GET  /attendance/mine                 my month (?month=2026-11)
    GET  /attendance/team                 HR and PM: everybody below me on one day (?date=2026-11-12)
    GET  /attendance/person/{emp_id}      HR and PM: one person's month
    POST /attendance/corrections          ask for a missed check-in / check-out (within 7 days)
    GET  /attendance/corrections/mine     my correction requests
    GET  /attendance/corrections/inbox    HR and PM: waiting requests of the people below me
    POST /attendance/corrections/{id}/decision   approve or reject
    POST /chat                            policy questions + my leave (apply / cancel with "reply yes to confirm")
    GET  /leave/balances                  my leave numbers
    GET  /leave/mine                      my leave requests
    POST /leave/documents                 upload a PDF / PNG / JPG for a leave (raw file in the body)
    POST /leave/apply                     website form (maternity is only possible here)
    POST /leave/{id}/cancel               cancel my leave
    GET  /leave/approvals                 leaves waiting for me (my team, or everyone for HR)
    POST /leave/{id}/decision             approve or reject (reporting manager or HR)
    GET  /leave/{id}/document-url         temporary link to a leave document
    POST /pending-actions/{id}/document   attach an uploaded document to the leave waiting for "yes"
    POST /wfh/apply                       ask to work from home (not leave: its own requests, no balance)
    GET  /wfh/mine                        my work from home requests
    POST /wfh/{id}/cancel                 cancel my request while it is still pending
    GET  /wfh/approvals                   requests waiting for the super admin (everyone else gets an empty list)
    POST /wfh/{id}/decision               approve or reject (super admin only)
    POST /payroll/payslips                HR only: upload a payslip PDF for an employee and month
    GET  /payroll/payslips/mine/years     every year from my joining year to the current year
    GET  /payroll/payslips/mine           January-December of one year (default: current year), whether a payslip exists for each month
    GET  /payroll/payslips/mine/{month}/download-url   my own payslip for one month (generated the first time it's asked for)
    POST /admin/employees                 HR only: add a new employee row (before creating their login)
    POST /register                        HR only: create a login for an existing employee
    POST /reset-password                  HR only: give an employee a new temporary password
    POST /internal/whatsapp/lookup        n8n only (X-Internal-Key): is this WhatsApp number one of ours?
    POST /internal/whatsapp/verify-password n8n only (X-Internal-Key): current password in, short-lived ticket out
    POST /internal/whatsapp/set-password    n8n only (X-Internal-Key): ticket + chosen password in, saved as temporary
    GET  /superadmin/government-ids       super admin only: who has submitted a government ID and who has not
    GET  /superadmin/government-ids/{emp_id}   super admin only: one person's ID with the full number (audited)
    GET  /superadmin/government-ids/{emp_id}/image-url   super admin only: temporary link to one side (?side=front)
    DELETE /superadmin/government-ids/{emp_id}  super admin only: clear it, so that person submits a new one
    GET  /superadmin/audit-log            super admin only: who was acted on, what, and when
    GET  /superadmin/employee-report      super admin only: every employee's attendance, leave taken, late check-ins and early leaves (?start_date=&end_date=)
    POST /superadmin/holidays             super admin only: add a company holiday (date + name)
    POST /superadmin/holidays/{date}      super admin only: change the date and/or name of the holiday on {date} (2026-12-25)
    DELETE /superadmin/holidays/{date}    super admin only: remove the holiday on {date}
    GET  /superadmin/whatsapp-numbers     super admin only: the numbers receiving the twice-daily report
    POST /superadmin/whatsapp-numbers     super admin only: add a number (label + phone number), max 10
    POST /superadmin/whatsapp-numbers/{id}          super admin only: change a number's label and phone number
    POST /superadmin/whatsapp-numbers/{id}/active   super admin only: switch a number off (kept on the list) or on
    DELETE /superadmin/whatsapp-numbers/{id}  super admin only: remove a number
    POST /superadmin/whatsapp-report/send-now  super admin only: send today's report right now (to test AiSensy)
    GET  /admin/attendance-settings       HR only: the network check switch and the office networks
    POST /admin/attendance-settings/network-check   HR only: turn the office-network restriction on or off
    POST /admin/office-networks           HR only: add an office network (label + CIDR)
    POST /admin/office-networks/{id}/active         HR only: turn one office network on or off
    POST /documents                       upload a shared document (raw file in the body); you become its owner
    GET  /documents                       everyone's file names, with my own access state on each
    GET  /documents/{id}                  one document's details (the owner also sees its request list)
    POST /documents/{id}/request          ask the owner for read-only access to a document that is not mine
    GET  /documents/requests/inbox        requests waiting for a decision, across documents I own
    GET  /documents/requests/mine         what happened to every access request I made
    POST /documents/requests/{id}/decision   the owner approves or denies a request (10 days, view-only)
    GET  /documents/{id}/download-url     temporary link to the file itself (owner, or active approved access)
    DELETE /documents/{id}                owner only: delete the document and its stored file
    GET  /messages/people                 everyone I may message (open: anyone, including HR/CEO/super admin)
    GET  /messages/conversations          my conversations from the last 24 hours, newest first, with unread counts
    GET  /messages/thread/{emp_id}         my messages with one person from the last 24 hours (marks it read)
    POST /messages/send                   send a message (text and/or an attachment) to one person
    POST /messages/attachments            upload a PDF / PNG / JPG to attach to a message (raw file in the body)

There is no public sign-up. HR creates every login.

Every employee has two one-time steps before the rest of the app opens: change the temporary
password, then submit a government ID. get_ready_employee below is the gate for both.
"""

import datetime
import logging
import os
import re
import secrets
import uuid
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware

from app.api.limits import (
    ALLOWED_DOCUMENT_TYPES,
    ALLOWED_GOVERNMENT_ID_IMAGE_TYPES,
    ALLOWED_MESSAGE_ATTACHMENT_TYPES,
    ALLOWED_SHARED_DOCUMENT_TYPES,
    MAXIMUM_DOCUMENT_BYTES,
    MAXIMUM_GOVERNMENT_ID_IMAGE_BYTES,
    MAXIMUM_MESSAGE_ATTACHMENT_BYTES,
    MAXIMUM_SHARED_DOCUMENT_BYTES,
)
from app.api.requests import (
    AttachDocumentRequest,
    AttendanceCorrectionRequest,
    AttendanceMarkRequest,
    ChangePasswordRequest,
    ChatRequest,
    CorrectionDecisionRequest,
    CreateEmployeeRequest,
    DocumentAccessDecisionRequest,
    GovernmentIdRequest,
    LeaveApplyRequest,
    NetworkCheckRequest,
    OfficeNetworkActiveRequest,
    OfficeNetworkRequest,
    SuperadminAttendanceRequest,
    SuperadminHolidayRequest,
    SuperadminLeaveRequest,
    LeaveDecisionRequest,
    LoginRequest,
    RegisterRequest,
    ResetPasswordRequest,
    WhatsAppLookupRequest,
    WhatsAppVerifyRequest,
    WhatsAppSetPasswordRequest,
    SendMessageRequest,
    WhatsAppNumberActiveRequest,
    WhatsAppNumberRequest,
    WfhApplyRequest,
)
from app.api.responses import (
    AttendanceCorrection,
    AttendanceMonthResponse,
    AttendanceTeamResponse,
    AttendanceTodayResponse,
    ChatHistoryMessage,
    ChatResponse,
    CredentialsResponse,
    GovernmentIdSavedResponse,
    GovernmentIdStatusResponse,
    Holiday,
    LoginResponse,
    ProfileResponse,
    SuperadminGovernmentIdListRow,
    SuperadminGovernmentIdResponse,
)
from app.core import downtime
from app.core import presence
from app.core import version
from app.core.config import get_setting
from app.core.logs import APP_LOG, ERROR_LOG, write_log
from app.identity import auth
from app.hr.attendance import device as attendance_device
from app.hr.attendance import service as attendance_service
from app.hr.documents import service as documents_service
from app.hr.documents import store as documents_store
from app.hr.employees import service as employees_service
from app.hr.government_id import service as government_id_service
from app.hr.leave import service as leave_service
from app.hr.leave import store as leave_store
from app.hr.wfh import service as wfh_service
from app.hr.messages import service as messages_service
from app.hr.payroll import service as payroll_service
from app.hr.payroll import store as payroll_store
from app.hr.reports import service as reports_service
from app.hr.reports import scheduler as reports_scheduler
from app.hr.attendance import checkout_reminder
from app.files import storage as storage_store
from app.rag.answer.assistant import answer_chat_message
from app.chat import store as chat_store
from app.hr.people import service as people_service
from app.hr.superadmin import service as superadmin_service
from app.identity.auth import HR_LEVEL_ROLES, AuthError
from app.hr.attendance.service import AttendanceError
from app.hr.leave.service import LeaveError
from app.hr.wfh.service import WfhError
from app.hr.payroll.service import PayrollError
from app.hr.reports.service import ReportError
from app.hr.government_id.service import GovernmentIdError


@asynccontextmanager
async def lifespan(app: FastAPI):
    reports_scheduler.start()
    checkout_reminder.start()
    yield
    reports_scheduler.stop()
    checkout_reminder.stop()


app = FastAPI(title="HR Policy Chatbot", lifespan=lifespan)


async def _downtime_middleware(request: Request, call_next):
    """Refuses a request for a page that DOWNTIME_PAGES currently marks down, before it reaches
    any route. See app/core/downtime.py for the page keys and which routes belong to each."""
    page_key = downtime.page_key_for_path(request.url.path)
    if page_key and page_key in downtime.get_down_pages():
        return JSONResponse(status_code=503, content={"detail": downtime.DOWNTIME_MESSAGE, "code": "page_down", "page": page_key})
    return await call_next(request)


app.add_middleware(BaseHTTPMiddleware, dispatch=_downtime_middleware)

# The website is normally served from the same address (through a proxy), so CORS stays off by default.
# If the website runs on its own address, list it in .env, for example:
#   CORS_ALLOWED_ORIGINS=https://hr.example.com,http://localhost:5173
allowed_origins = [origin.strip() for origin in os.getenv("CORS_ALLOWED_ORIGINS", "").split(",") if origin.strip()]
if allowed_origins:
    app.add_middleware(CORSMiddleware, allow_origins=allowed_origins, allow_methods=["GET", "POST", "DELETE"],
                       allow_headers=["Authorization", "Content-Type"], expose_headers=["Retry-After"])


# auto_error=False so that a missing token gives our own 401 message (the default would be 403).
bearer_scheme = HTTPBearer(auto_error=False)


@app.exception_handler(AuthError)
def handle_auth_error(request, error):
    """Turn an AuthError raised anywhere into a normal JSON error response."""
    headers = {}
    if error.status_code == 401:
        headers["WWW-Authenticate"] = "Bearer"
    if error.status_code == 429:
        headers["Retry-After"] = str(auth.LOCK_MINUTES * 60)      # seconds; the lock lasts this long
    return JSONResponse(status_code=error.status_code, content={"detail": error.message, "code": error.code},
                        headers=headers or None)


@app.exception_handler(PayrollError)
def handle_payroll_error(request, error):
    return JSONResponse(status_code=error.status_code, content={"detail": error.message, "code": "payroll"})


@app.exception_handler(LeaveError)
def handle_leave_error(request, error):
    """A broken leave rule (for example "only 3 days left") becomes a normal JSON error."""
    return JSONResponse(status_code=error.status_code, content={"detail": error.message, "code": "leave_rule"})


@app.exception_handler(AttendanceError)
def handle_attendance_error(request, error):
    """A broken attendance rule (for example "you already checked in") becomes a normal JSON error."""
    return JSONResponse(status_code=error.status_code, content={"detail": error.message, "code": "attendance_rule"})


@app.exception_handler(GovernmentIdError)
def handle_government_id_error(request, error):
    """A rejected government ID (wrong number, missing side, already on file) becomes a normal JSON error."""
    return JSONResponse(status_code=error.status_code, content={"detail": error.message, "code": "government_id"})


@app.exception_handler(ReportError)
def handle_report_error(request, error):
    """A broken WhatsApp-report rule (for example "already 10 numbers") becomes a normal JSON error."""
    return JSONResponse(status_code=error.status_code, content={"detail": error.message, "code": "report_rule"})


@app.exception_handler(WfhError)
def handle_wfh_error(request, error):
    """A broken work from home rule (for example "weekend dates") becomes a normal JSON error."""
    return JSONResponse(status_code=error.status_code, content={"detail": error.message, "code": "wfh_rule"})


@app.exception_handler(Exception)
def handle_unexpected_error(request, error):
    """Any error that nothing above caught: write it, with its full traceback, to data/logs/errors.log
    and answer exactly as the server would on its own (a plain 500). Only the path is written, never the
    query string, which could hold a name or a token."""
    write_log(ERROR_LOG, f"Unhandled error on {request.method} {request.url.path}", log_level=logging.ERROR,
              exc_info=(type(error), error, error.__traceback__))
    return PlainTextResponse("Internal Server Error", status_code=500)


# ------------------------------------------------------------------ who is calling?
def get_current_employee(credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme)):
    """Any valid login token. Used by /change-password."""
    if credentials is None:
        raise AuthError(401, "Please log in first.")
    employee = auth.load_employee_from_token(credentials.credentials)
    presence.mark_active(employee["employee_id"])     # the green "online" dot in Messages reads this
    return employee


def get_password_set_employee(employee: dict = Depends(get_current_employee)):
    """A valid token AND the temporary password has been replaced. Used by the government ID step,
    which is the only thing an employee may do before that ID is on file."""
    if employee["must_change_password"]:
        raise AuthError(403, "Please change your temporary password first (POST /change-password).", "must_change_password")
    return employee


def get_ready_employee(employee: dict = Depends(get_password_set_employee)):
    """
    A valid token AND both one-time steps are done: the temporary password is replaced and the
    government ID (Aadhaar or PAN) is on file. Every endpoint except login, change-password and
    the government ID step itself depends on this.
    """
    if government_id_service.needs_submission(employee):
        raise AuthError(403, "Please submit your government ID first (POST /government-id).", "must_submit_government_id")
    return employee


def require_hr(employee: dict = Depends(get_ready_employee)):
    """Only HR may continue."""
    if employee["role"] not in HR_LEVEL_ROLES:
        raise AuthError(403, "Only HR can do this.")
    return employee


def require_superadmin(employee: dict = Depends(get_ready_employee)):
    """Only the super admin may continue."""
    if employee["role"] != "superadmin":
        raise AuthError(403, "Only the super admin can do this.")
    return employee


def require_internal_caller(x_internal_key: str | None = Header(default=None, alias="X-Internal-Key")):
    """
    Not a person: the n8n WhatsApp workflow calling us machine to machine with a shared key.
    These endpoints carry no login token, so this header is the only thing standing in front of them.
    Keep them off the public internet as well; the key is a second lock, not the first one.
    """
    expected_key = get_setting("INTERNAL_API_KEY")
    if not expected_key:
        raise AuthError(503, "The internal API is switched off. Set INTERNAL_API_KEY in .env to use it.")
    if not x_internal_key or not secrets.compare_digest(x_internal_key, expected_key):
        raise AuthError(401, "Not allowed.")


MESSAGES_SHOWN_TO_THE_AI = 6      # the AI reads the last 3 questions and 3 answers


# ------------------------------------------------------------------ endpoints
@app.get("/health")
def health_check():
    """Tells a load balancer or a person that the server is running."""
    return {"status": "ok"}


@app.get("/version")
def version_info():
    """Which build is running: the short git commit it started from, that commit's date and when the server started.
    The deploy script compares it with the commit it just pulled. Open to everyone, like /health."""
    return version.get_version()


@app.get("/system/downtime")
def system_downtime_status():
    """Public, no login needed: which pages are down for planned maintenance right now (see
    DOWNTIME_PAGES in app/core/downtime.py). The frontend polls this to show a maintenance
    screen on the matching pages instead of waiting for each of their requests to fail.

    It also carries EMERGENCY_BROADCAST, the short notice the website shows at the top of every
    page (null when there is none). It rides along here because the frontend already polls this
    endpoint once a minute and it needs no login, so the notice also reaches the login page."""
    return {"down_pages": sorted(downtime.get_down_pages()),
            "emergency_broadcast": downtime.get_emergency_broadcast()}


@app.post("/login", response_model=LoginResponse)
def login(request: LoginRequest):
    """Employee id + password in, token out."""
    result = auth.authenticate(request.emp_id, request.password)
    # The website hides the attendance section for the CEO and the CTO, and shows the team pages to HR and the PM.
    return dict(result, attendance_access=attendance_service.get_access_level(result) or "none")


@app.post("/change-password")
def change_password(request: ChangePasswordRequest, employee: dict = Depends(get_current_employee)):
    """Set your own password. Afterwards every old token stops working, so log in again."""
    auth.change_password(employee["employee_id"], request.current_password, request.new_password)
    return {"message": "Password changed. Please log in again with your new password."}


# ------------------------------------------------------------------ government ID (Aadhaar / PAN)
# These depend on get_password_set_employee, not get_ready_employee: submitting the ID is the one
# thing an employee may do while the ID is still missing. Everything else answers 403 until it is in.
@app.get("/government-id", response_model=GovernmentIdStatusResponse)
def read_my_government_id(employee: dict = Depends(get_password_set_employee)):
    """My own government ID. The number is always masked ("Aadhaar ending 1234"), never sent in full."""
    return government_id_service.describe_own(employee)


# async because the file arrives in the request body; the blocking upload runs in a worker thread.
@app.post("/government-id/images")
async def upload_government_id_image(request: Request, side: Literal["front", "back"] = Query(),
                                     employee: dict = Depends(get_password_set_employee)):
    """
    Upload one side of my ID. Send the raw file as the body, with Content-Type image/png,
    image/jpeg or application/pdf. Returns the path to send as front_image_path / back_image_path
    on POST /government-id - until that call is made the file is attached to nothing.

    The stored name comes from the content type checked here, not from the client, so the type can
    be trusted later. Aadhaar needs side=front and side=back; PAN needs side=front only.
    """
    content_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if content_type not in ALLOWED_GOVERNMENT_ID_IMAGE_TYPES:
        raise GovernmentIdError("Upload a PNG, JPG or PDF of your ID.", 415)
    declared_size = request.headers.get("content-length", "")
    if declared_size.isdigit() and int(declared_size) > MAXIMUM_GOVERNMENT_ID_IMAGE_BYTES:
        raise GovernmentIdError("The file is too large. The limit is 5 MB.", 413)

    file_bytes = await request.body()
    if not file_bytes:
        raise GovernmentIdError("The file is empty.", 400)
    if len(file_bytes) > MAXIMUM_GOVERNMENT_ID_IMAGE_BYTES:
        raise GovernmentIdError("The file is too large. The limit is 5 MB.", 413)

    image_path = government_id_service.build_image_path(employee["employee_id"], side, content_type)
    try:
        await run_in_threadpool(storage_store.upload_file, storage_store.GOVERNMENT_IDS_BUCKET,
                                image_path, file_bytes, content_type)
    except Exception:
        write_log(ERROR_LOG, "Government ID image upload failed", log_level=logging.ERROR, exc_info=True)
        raise HTTPException(status_code=502, detail="The image could not be saved right now. Please try again.")
    return {"side": side, "image_path": image_path, "content_type": content_type}


@app.post("/government-id", response_model=GovernmentIdSavedResponse)
def submit_my_government_id(request: GovernmentIdRequest, employee: dict = Depends(get_password_set_employee)):
    """
    Submit my government ID once: Aadhaar (front and back images) or PAN (front image only).
    Upload the images first with POST /government-id/images and send their paths here.

    After this the rest of the app opens in the same session; there is no second login. Nobody can
    replace their own ID afterwards - only the super admin can clear it.
    """
    result = government_id_service.submit(employee, request.id_type, request.id_number,
                                          request.front_image_path, request.back_image_path)
    write_log(APP_LOG, f"Government ID submitted by {employee['emp_id']}")
    return result


@app.post("/admin/employees")
def create_employee(request: CreateEmployeeRequest, hr_employee: dict = Depends(require_hr)):
    """HR only. Adds a new employee row. Call /register afterwards to give them a login."""
    result = employees_service.create_employee(request.model_dump())
    write_log(APP_LOG, f"Employee {result['emp_id']} created by {hr_employee['emp_id']}")
    return result


@app.post("/register", response_model=CredentialsResponse)
def register(request: RegisterRequest, hr_employee: dict = Depends(require_hr)):
    """HR only. Creates the login for an employee that already exists in the employee table."""
    result = auth.create_credentials(request.emp_id, request.role)
    write_log(APP_LOG, f"Login created for {result['emp_id']} (role {result['role']}) by {hr_employee['emp_id']}")
    return result


@app.post("/reset-password", response_model=CredentialsResponse)
def reset_password(request: ResetPasswordRequest, hr_employee: dict = Depends(require_hr)):
    """HR only. New temporary password for a forgotten password or a locked account."""
    result = auth.reset_password(request.emp_id)
    write_log(APP_LOG, f"Password reset for {result['emp_id']} by {hr_employee['emp_id']}")
    return result


# ------------------------------------------------------------------ WhatsApp password reset (n8n)
# Nothing here is logged with the phone number or the password in it.
@app.post("/internal/whatsapp/lookup")
def whatsapp_lookup(request: WhatsAppLookupRequest, _=Depends(require_internal_caller)):
    """Turn 1. 200 means the bot may ask for the current password; 404 and 429 are errors it reads out."""
    record = auth.find_employee_for_whatsapp(request.phone_number)
    return {"emp_id": record["emp_id"], "full_name": record["full_name"]}


@app.post("/internal/whatsapp/verify-password")
def whatsapp_verify_password(request: WhatsAppVerifyRequest, _=Depends(require_internal_caller)):
    """Turn 2. Current password in, short-lived reset_ticket out. 401 and 429 are read out by the bot."""
    return auth.verify_current_password_from_whatsapp(request.phone_number, request.current_password)


@app.post("/internal/whatsapp/set-password")
def whatsapp_set_password(request: WhatsAppSetPasswordRequest, _=Depends(require_internal_caller)):
    """Turn 3. The chosen password is saved as a TEMPORARY one: still must be changed on the website."""
    result = auth.set_temporary_password_from_whatsapp(
        request.phone_number, request.reset_ticket, request.new_password)
    write_log(APP_LOG, f"Temporary password set over WhatsApp for {result['emp_id']}")
    return result


@app.get("/me")
def read_me(employee: dict = Depends(get_current_employee)):
    """Who is logged in. Works even before the temporary password is changed, so a page refresh
    during either one-time step still knows which step is left."""
    return dict({k: employee[k] for k in ("emp_id", "full_name", "dept", "role", "must_change_password")},
                must_submit_government_id=government_id_service.needs_submission(employee),
                attendance_access=attendance_service.get_access_level(employee) or "none")


# These are normal "def" endpoints (not "async def") on purpose: they make blocking network calls,
# so FastAPI runs them in a worker thread and other requests are not blocked.
@app.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest, employee: dict = Depends(get_ready_employee)):
    """Answer one message: a policy question, a question about my leave, or a leave action. Needs a login token."""
    write_log(APP_LOG, f"Chat request from {employee['emp_id']}")
    asked_at = datetime.datetime.now(datetime.timezone.utc)
    try:
        history = chat_store.list_messages(employee["employee_id"], MESSAGES_SHOWN_TO_THE_AI)
    except Exception:
        write_log(ERROR_LOG, "Could not read the chat history (the answer continues without it)", log_level=logging.ERROR, exc_info=True)
        history = []
    try:
        result = answer_chat_message(employee, request.question, history)
        try:
            question_row, answer_row = chat_store.save_exchange(
                employee["employee_id"], request.question.strip(), asked_at, result["answer"], result.get("sources"),
                datetime.datetime.now(datetime.timezone.utc))
            result = dict(result, asked_at=question_row["created_at"], answered_at=answer_row["created_at"])
        except Exception:
            write_log(ERROR_LOG, "Could not save the chat messages (the answer is still sent)", log_level=logging.ERROR, exc_info=True)
        return result
    except ValueError as error:
        # An empty question (for example, only spaces).
        raise HTTPException(status_code=400, detail=str(error))
    except Exception:
        # Log the real error for us, but send the client a safe, generic message.
        write_log(ERROR_LOG, "Chat request failed", log_level=logging.ERROR, exc_info=True)
        raise HTTPException(
            status_code=502,
            detail="The assistant could not answer right now. Please try again in a moment.",
        )


@app.get("/me/profile", response_model=ProfileResponse)
def read_my_profile(employee: dict = Depends(get_ready_employee)):
    """My own details. There is no way to ask for anybody else's here."""
    return people_service.read_own_profile(employee)


@app.get("/chat/history", response_model=list[ChatHistoryMessage])
def chat_history(limit: int = Query(chat_store.MESSAGES_KEPT_PER_EMPLOYEE, ge=1, le=100),
                 before_id: int | None = Query(None, ge=1),
                 employee: dict = Depends(get_ready_employee)):
    """My own saved chat messages, oldest first. The database keeps only the newest
    chat_store.MESSAGES_KEPT_PER_EMPLOYEE of them, so there is normally no older page."""
    return chat_store.list_messages(employee["employee_id"], limit, before_id)


# ------------------------------------------------------------------ attendance
def get_client_ip(request: Request):
    """The address the request came from. Behind a proxy (set TRUST_PROXY_HEADERS=true) it is the first X-Forwarded-For address."""
    if os.getenv("TRUST_PROXY_HEADERS", "").strip().lower() == "true":
        forwarded_for = request.headers.get("x-forwarded-for", "")
        if forwarded_for:
            return forwarded_for.split(",")[0].strip()
    return request.client.host if request.client else ""


@app.get("/attendance/today", response_model=AttendanceTodayResponse)
def attendance_today(employee: dict = Depends(get_ready_employee)):
    return attendance_service.get_today_state(employee)


@app.post("/attendance/check-in", response_model=AttendanceTodayResponse)
def attendance_check_in(request: Request, body: AttendanceMarkRequest | None = None, employee: dict = Depends(get_ready_employee)):
    """The body is optional (older screens send none). A reason is kept only when the check-in is late."""
    return attendance_service.check_in(employee, get_client_ip(request), body.reason if body else None,
                                       device=attendance_device.read_device_info(request.headers))


@app.post("/attendance/check-out", response_model=AttendanceTodayResponse)
def attendance_check_out(request: Request, body: AttendanceMarkRequest | None = None, employee: dict = Depends(get_ready_employee)):
    """The body is optional (older screens send none). A reason is kept only when the check-out is before office end."""
    return attendance_service.check_out(employee, get_client_ip(request), body.reason if body else None,
                                        device=attendance_device.read_device_info(request.headers))


@app.get("/attendance/mine", response_model=AttendanceMonthResponse)
def attendance_mine(month: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"), employee: dict = Depends(get_ready_employee)):
    return attendance_service.get_my_month(employee, month)


@app.get("/attendance/team", response_model=AttendanceTeamResponse)
def attendance_team(date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"), employee: dict = Depends(get_ready_employee)):
    """HR and the PM: everybody below them on one day (today when no date is given)."""
    return attendance_service.get_team_day(employee, date)


@app.get("/attendance/person/{emp_id}", response_model=AttendanceMonthResponse)
def attendance_person(emp_id: str, month: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
                      employee: dict = Depends(get_ready_employee)):
    return attendance_service.get_person_month(employee, emp_id, month)


@app.get("/holidays", response_model=list[Holiday])
def company_holidays(employee: dict = Depends(get_ready_employee)):
    """The company holiday list, in date order. Everyone who is logged in can read it."""
    return attendance_service.list_company_holidays()


@app.post("/attendance/corrections", response_model=AttendanceCorrection)
def attendance_ask_correction(request: AttendanceCorrectionRequest, employee: dict = Depends(get_ready_employee)):
    return attendance_service.create_correction(employee, request.work_date, request.check_in_time, request.check_out_time, request.reason)


@app.get("/attendance/corrections/mine", response_model=list[AttendanceCorrection])
def attendance_my_corrections(employee: dict = Depends(get_ready_employee)):
    return attendance_service.list_my_corrections(employee)


@app.get("/attendance/corrections/inbox", response_model=list[AttendanceCorrection])
def attendance_correction_inbox(employee: dict = Depends(get_ready_employee)):
    return attendance_service.list_correction_inbox(employee)


@app.post("/attendance/corrections/{correction_id}/decision", response_model=AttendanceCorrection)
def attendance_decide_correction(correction_id: int, request: CorrectionDecisionRequest, employee: dict = Depends(get_ready_employee)):
    decided = attendance_service.decide_correction(employee, correction_id, request.decision, request.note)
    write_log(APP_LOG, f"Attendance correction {correction_id} {request.decision} by {employee['emp_id']}")
    return decided


@app.get("/celebrations")
def celebrations(employee: dict = Depends(get_ready_employee)):
    """Birthdays and work anniversaries of today (India date), for the home page."""
    return people_service.get_celebrations(leave_service.get_today())


# ------------------------------------------------------------------ super admin
@app.get("/superadmin/employees")
def superadmin_employees(admin: dict = Depends(require_superadmin)):
    return superadmin_service.list_employees(admin)


@app.get("/superadmin/leave-types")
def superadmin_leave_types(admin: dict = Depends(require_superadmin)):
    return superadmin_service.list_leave_types(admin)


@app.get("/superadmin/leave-balances/{emp_id}")
def superadmin_leave_balances(emp_id: str, on_date: datetime.date | None = None, admin: dict = Depends(require_superadmin)):
    return superadmin_service.get_leave_balances(admin, emp_id, on_date or leave_service.get_today())


@app.post("/superadmin/leave")
def superadmin_apply_leave(request: SuperadminLeaveRequest, admin: dict = Depends(require_superadmin)):
    result = superadmin_service.apply_leave(admin, request.emp_id, request.leave_type, request.start_date, request.end_date,
                                            request.day_type, request.reason)
    write_log(APP_LOG, f"Super admin {admin['emp_id']} applied leave {result['leave_id']} for {request.emp_id}")
    return result


@app.post("/superadmin/attendance")
def superadmin_mark_attendance(request: SuperadminAttendanceRequest, admin: dict = Depends(require_superadmin)):
    result = superadmin_service.mark_attendance(admin, request.emp_id, request.work_date, request.check_in_time, request.check_out_time)
    write_log(APP_LOG, f"Super admin {admin['emp_id']} set attendance of {request.emp_id} on {request.work_date}")
    return result


@app.get("/superadmin/government-ids", response_model=list[SuperadminGovernmentIdListRow])
def list_government_ids(admin: dict = Depends(require_superadmin)):
    """Super admin only. Everyone active, and whether their government ID is on file (number masked)."""
    return government_id_service.list_submission_states(admin)


@app.get("/superadmin/government-ids/{emp_id}", response_model=SuperadminGovernmentIdResponse)
def read_government_id(emp_id: str, admin: dict = Depends(require_superadmin)):
    """Super admin only. One person's ID with the FULL number. Every read is written to the audit log."""
    return government_id_service.read_full_id(admin, emp_id)


@app.get("/superadmin/government-ids/{emp_id}/image-url")
def government_id_image_url(emp_id: str, side: Literal["front", "back"] = Query(),
                            admin: dict = Depends(require_superadmin)):
    """Super admin only. A temporary link to one side of a stored ID."""
    image_path = government_id_service.get_image_path(admin, emp_id, side)
    return {"url": storage_store.create_signed_link(storage_store.GOVERNMENT_IDS_BUCKET, image_path),
            "valid_for_seconds": storage_store.SIGNED_LINK_SECONDS,
            "content_type": government_id_service.content_type_for_path(image_path)}


@app.delete("/superadmin/government-ids/{emp_id}")
def clear_government_id(emp_id: str, admin: dict = Depends(require_superadmin)):
    """Super admin only. Clear one person's ID, so they are asked for a new one at their next login."""
    return government_id_service.clear(admin, emp_id)


@app.get("/superadmin/audit-log")
def superadmin_audit_log_endpoint(limit: int = Query(50, ge=1, le=200), admin: dict = Depends(require_superadmin)):
    """Who the super admin acted on, what was done, and when. Newest first."""
    return superadmin_service.list_audit_log(admin, limit)


@app.get("/superadmin/employee-report")
def superadmin_employee_report(start_date: datetime.date | None = None, end_date: datetime.date | None = None, admin: dict = Depends(require_superadmin)):
    """All employees for one period (this month up to today when no dates are given). Late means after the late time (10:15), early leave means before 7 PM."""
    return superadmin_service.get_employee_report(admin, start_date, end_date)


# ------------------------------------------------------------------ company holidays (super admin)
# Everyone reads the list with GET /holidays. Changes are written to the super admin audit log.
@app.post("/superadmin/holidays")
def superadmin_add_holiday(request: SuperadminHolidayRequest, admin: dict = Depends(require_superadmin)):
    result = superadmin_service.add_holiday(admin, request.holiday_date, request.name)
    write_log(APP_LOG, f"Holiday {result['holiday']['name']} added on {request.holiday_date} by {admin['emp_id']}")
    return result


@app.post("/superadmin/holidays/{holiday_date}")
def superadmin_edit_holiday(holiday_date: datetime.date, request: SuperadminHolidayRequest, admin: dict = Depends(require_superadmin)):
    """The day in the address is the holiday as it is now; the day in the body is where it should be after the change."""
    result = superadmin_service.edit_holiday(admin, holiday_date, request.holiday_date, request.name)
    write_log(APP_LOG, f"Holiday of {holiday_date} changed by {admin['emp_id']}")
    return result


@app.delete("/superadmin/holidays/{holiday_date}")
def superadmin_remove_holiday(holiday_date: datetime.date, admin: dict = Depends(require_superadmin)):
    result = superadmin_service.remove_holiday(admin, holiday_date)
    write_log(APP_LOG, f"Holiday of {holiday_date} removed by {admin['emp_id']}")
    return result


# ------------------------------------------------------------------ WhatsApp daily report (super admin)
@app.get("/superadmin/whatsapp-numbers")
def list_whatsapp_numbers(admin: dict = Depends(require_superadmin)):
    """Every number that receives the twice-daily report (11am and 5pm India time), oldest first."""
    return reports_service.list_numbers(admin)


@app.post("/superadmin/whatsapp-numbers")
def add_whatsapp_number(request: WhatsAppNumberRequest, admin: dict = Depends(require_superadmin)):
    """Add one number. Up to 10 at a time; remove one first to add another."""
    result = reports_service.add_number(admin, request.label, request.phone_number)
    write_log(APP_LOG, f"WhatsApp report number {result['phone_number']} added by {admin['emp_id']}")
    return result


@app.post("/superadmin/whatsapp-numbers/{number_id}")
def edit_whatsapp_number(number_id: int, request: WhatsAppNumberRequest, admin: dict = Depends(require_superadmin)):
    """Change the label and phone number of one entry."""
    result = reports_service.edit_number(admin, number_id, request.label, request.phone_number)
    write_log(APP_LOG, f"WhatsApp report number {result['phone_number']} changed by {admin['emp_id']}")
    return result


@app.post("/superadmin/whatsapp-numbers/{number_id}/active")
def set_whatsapp_number_active(number_id: int, request: WhatsAppNumberActiveRequest, admin: dict = Depends(require_superadmin)):
    """Switch one entry off (it stays on the list but gets no report) or back on."""
    result = reports_service.set_number_active(admin, number_id, request.is_active)
    write_log(APP_LOG, f"WhatsApp report number {result['phone_number']} set active={request.is_active} by {admin['emp_id']}")
    return result


@app.delete("/superadmin/whatsapp-numbers/{number_id}")
def remove_whatsapp_number(number_id: int, admin: dict = Depends(require_superadmin)):
    result = reports_service.remove_number(admin, number_id)
    write_log(APP_LOG, f"WhatsApp report number {result['phone_number']} removed by {admin['emp_id']}")
    return {"message": "The number was removed."}


@app.post("/superadmin/whatsapp-report/send-now")
def send_whatsapp_report_now(admin: dict = Depends(require_superadmin)):
    """Builds and sends today's report right away, to every configured number - mainly to test
    the AiSensy setup without waiting for 11am or 5pm. One result per number."""
    return reports_service.send_daily_report_now(admin)


# ------------------------------------------------------------------ attendance admin (HR: office network)
@app.get("/admin/attendance-settings")
def admin_attendance_settings(hr_employee: dict = Depends(require_hr)):
    return attendance_service.get_admin_settings(hr_employee)


@app.post("/admin/attendance-settings/network-check")
def admin_set_network_check(request: NetworkCheckRequest, hr_employee: dict = Depends(require_hr)):
    result = attendance_service.set_network_check(hr_employee, request.enabled)
    write_log(APP_LOG, f"Network check set to {request.enabled} by {hr_employee['emp_id']}")
    return result


@app.post("/admin/office-networks")
def admin_add_office_network(request: OfficeNetworkRequest, hr_employee: dict = Depends(require_hr)):
    result = attendance_service.add_office_network(hr_employee, request.label, request.cidr)
    write_log(APP_LOG, f"Office network {result['label']} ({result['cidr']}) added by {hr_employee['emp_id']}")
    return result


@app.post("/admin/office-networks/{network_id}/active")
def admin_set_office_network_active(network_id: int, request: OfficeNetworkActiveRequest, hr_employee: dict = Depends(require_hr)):
    result = attendance_service.set_office_network_active(hr_employee, network_id, request.is_active)
    write_log(APP_LOG, f"Office network {network_id} set active={request.is_active} by {hr_employee['emp_id']}")
    return result


# ------------------------------------------------------------------ leave (website)
def load_employee_row(employee):
    """The full employee row (gender, manager ...) of the logged-in employee."""
    return leave_store.get_employee_row(employee["employee_id"])


@app.get("/leave/balances")
def leave_balances(employee: dict = Depends(get_ready_employee)):
    return leave_store.get_leave_balances(employee["employee_id"], leave_service.get_today())


@app.get("/leave/mine")
def my_leaves(status: Literal["pending", "approved", "rejected", "cancelled"] | None = None,
              employee: dict = Depends(get_ready_employee)):
    leave_types = leave_store.get_leave_types()
    rows = leave_store.list_leave_requests(employee["employee_id"], status)
    approvers = leave_store.get_employees_by_ids([row["approver_id"] for row in rows if row.get("approver_id")])
    return [dict(row,
                 description=leave_service.describe_leave_row(row, leave_types),
                 decided_by_name=(approvers.get(row.get("approver_id")) or {}).get("full_name"))
            for row in rows]


def make_safe_filename(filename):
    """Keep letters, digits, dot, dash and underscore only, so the stored path is always safe."""
    return re.sub(r"[^A-Za-z0-9._-]", "_", filename)[-80:]


# async because the file arrives in the request body; the blocking upload runs in a worker thread.
@app.post("/leave/documents")
async def upload_leave_document(request: Request, filename: str = Query(min_length=1, max_length=120),
                                employee: dict = Depends(get_ready_employee)):
    """Send the raw file as the body, with Content-Type application/pdf, image/png or image/jpeg."""
    content_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if content_type not in ALLOWED_DOCUMENT_TYPES:
        raise LeaveError("Only PDF, PNG or JPG files can be uploaded.", 415)
    declared_size = request.headers.get("content-length", "")
    if declared_size.isdigit() and int(declared_size) > MAXIMUM_DOCUMENT_BYTES:
        raise LeaveError("The file is too large. The limit is 5 MB.", 413)

    file_bytes = await request.body()
    if not file_bytes:
        raise LeaveError("The file is empty.", 400)
    if len(file_bytes) > MAXIMUM_DOCUMENT_BYTES:
        raise LeaveError("The file is too large. The limit is 5 MB.", 413)

    document_path = f"{employee['employee_id']}/{uuid.uuid4().hex}-{make_safe_filename(filename)}"
    try:
        await run_in_threadpool(storage_store.upload_file, storage_store.LEAVE_DOCUMENTS_BUCKET, document_path, file_bytes, content_type)
    except Exception:
        write_log(ERROR_LOG, "Document upload failed", log_level=logging.ERROR, exc_info=True)
        raise HTTPException(status_code=502, detail="The document could not be saved right now. Please try again.")
    return {"document_path": document_path}


@app.post("/leave/apply")
def apply_leave(request: LeaveApplyRequest, employee: dict = Depends(get_ready_employee)):
    """Apply on the website. Maternity leave can only be applied here (document required)."""
    leave_service.refuse_superadmin(employee)
    result = leave_service.apply_on_website(
        load_employee_row(employee), 
        request.leave_type, 
        request.start_date, 
        request.end_date,
        request.day_type, 
        request.reason, 
        request.document_path)
    return {"leave_id": result["leave"]["id"], "status": "pending", "approver": result["approver_name"],
            "message": f"Your request was sent to {result['approver_name']} for approval."}


@app.post("/leave/{leave_id}/cancel")
def cancel_my_leave(leave_id: int, employee: dict = Depends(get_ready_employee)):
    leave_service.cancel_leave(load_employee_row(employee), leave_id)
    return {"message": "The leave was cancelled."}


@app.get("/leave/approvals")
def leave_approvals(employee: dict = Depends(get_ready_employee)):
    """Leaves waiting for this person to decide. Only the super admin decides any leave, so everyone
    else (including HR) gets an empty list here."""
    return leave_service.list_approvals(employee)


@app.post("/leave/{leave_id}/decision")
def decide_leave(leave_id: int, request: LeaveDecisionRequest, employee: dict = Depends(get_ready_employee)):
    updated_row = leave_service.decide_leave(employee, leave_id, request.decision, request.note)
    write_log(APP_LOG, f"Leave {leave_id} {request.decision} by {employee['emp_id']}")
    return {"leave_id": updated_row["id"], "status": updated_row["status"]}


@app.get("/leave/{leave_id}/document-url")
def leave_document_url(leave_id: int, employee: dict = Depends(get_ready_employee)):
    document_path = leave_service.check_can_read_document(employee, leave_id)
    return {"url": storage_store.create_signed_link(storage_store.LEAVE_DOCUMENTS_BUCKET, document_path),
            "valid_for_seconds": storage_store.SIGNED_LINK_SECONDS}


@app.post("/pending-actions/{action_id}/document")
def attach_document(action_id: int, request: AttachDocumentRequest, employee: dict = Depends(get_ready_employee)):
    """The employee uploaded a document while the chat waits for "yes"."""
    leave_service.attach_document_to_action(load_employee_row(employee), action_id, request.document_path)
    return {"message": "Document added. Reply yes in the chat to confirm your leave."}


# ------------------------------------------------------------------ work from home (website)
# Not leave: its own table and rules (app/hr/wfh). The super admin decides, like leave.
@app.post("/wfh/apply")
def apply_wfh(request: WfhApplyRequest, employee: dict = Depends(get_ready_employee)):
    wfh_service.refuse_superadmin(employee)
    result = wfh_service.apply_on_website(load_employee_row(employee), request.start_date, request.end_date, request.day_type, request.reason)
    return {"wfh_id": result["wfh"]["id"], "status": "pending", "approver": result["approver_name"],
            "message": f"Your request was sent to {result['approver_name']} for approval."}


@app.get("/wfh/mine")
def my_wfh_requests(status: Literal["pending", "approved", "rejected", "cancelled"] | None = None,
                    employee: dict = Depends(get_ready_employee)):
    return wfh_service.list_my_requests(employee["employee_id"], status)


@app.post("/wfh/{wfh_id}/cancel")
def cancel_my_wfh(wfh_id: int, employee: dict = Depends(get_ready_employee)):
    wfh_service.cancel_wfh(load_employee_row(employee), wfh_id)
    return {"message": "The request was cancelled."}


@app.get("/wfh/approvals")
def wfh_approvals(employee: dict = Depends(get_ready_employee)):
    """Requests waiting for this person to decide. Only the super admin decides, so everyone else gets an empty list."""
    return wfh_service.list_approvals(employee)


@app.post("/wfh/{wfh_id}/decision")
def decide_wfh(wfh_id: int, request: LeaveDecisionRequest, employee: dict = Depends(get_ready_employee)):
    updated_row = wfh_service.decide_wfh(employee, wfh_id, request.decision, request.note)
    write_log(APP_LOG, f"Work from home request {wfh_id} {request.decision} by {employee['emp_id']}")
    return {"wfh_id": updated_row["id"], "status": updated_row["status"]}


# ------------------------------------------------------------------ payslips (HR uploads, employees ask the chat)
@app.post("/payroll/payslips")
async def upload_payslip(request: Request, emp_id: str = Query(min_length=1, max_length=50), month: str = Query(pattern=r"^\d{4}-\d{2}$"),
                         net_pay: float | None = Query(default=None, ge=0), hr_employee: dict = Depends(require_hr)):
    """HR only. Send the PDF as the raw body (Content-Type application/pdf). Employees then get it through the chat."""
    if (request.headers.get("content-type") or "").split(";")[0].strip().lower() != "application/pdf":
        raise PayrollError("Payslips must be PDF files.", 415)
    file_bytes = await request.body()
    if not file_bytes or len(file_bytes) > MAXIMUM_DOCUMENT_BYTES:
        raise PayrollError("The PDF must not be empty and must be at most 5 MB.", 413)

    details, pay_month = payroll_service.check_payslip_upload(emp_id, month)
    file_path = f"{details['id']}/{pay_month.isoformat()}-{uuid.uuid4().hex}.pdf"
    try:
        await run_in_threadpool(storage_store.upload_file, payroll_service.PAYSLIPS_BUCKET, file_path, file_bytes, "application/pdf")
        await run_in_threadpool(payroll_store.save_payslip, details["id"], pay_month, net_pay, file_path)
    except Exception:
        write_log(ERROR_LOG, "Payslip upload failed", log_level=logging.ERROR, exc_info=True)
        raise HTTPException(status_code=502, detail="The payslip could not be saved right now. Please try again.")
    write_log(APP_LOG, f"Payslip {month} for {details['emp_id']} uploaded by {hr_employee['emp_id']}")
    return {"emp_id": details["emp_id"], "month": month, "message": "Payslip saved."}


@app.get("/payroll/payslips/mine/years")
def my_payslip_years(employee: dict = Depends(get_ready_employee)):
    """Every year from my joining year to the current year, newest first."""
    return payroll_service.list_my_payslip_years(employee)


@app.get("/payroll/payslips/mine")
def my_payslip_months(year: int | None = Query(default=None, ge=2000, le=2100), employee: dict = Depends(get_ready_employee)):
    """January-December of one year (the current year when none is given). Each month is marked with
    whether a payslip already exists, and - if it falls before I joined or after the current month -
    why it is disabled."""
    return payroll_service.list_my_payslip_months(employee, year)


@app.get("/payroll/payslips/mine/{month}/download-url")
def my_payslip_download_url(month: str, employee: dict = Depends(get_ready_employee)):
    """A temporary link to my own payslip for one month (format: 2026-10). Generated on first request."""
    return payroll_service.get_or_build_payslip_link(employee, month)


# ------------------------------------------------------------------ shared documents (everyone: upload, list, request, decide)
def make_safe_document_filename(filename):
    """Same rule as leave documents: letters, digits, dot, dash and underscore only."""
    return make_safe_filename(filename)


@app.post("/documents")
async def upload_shared_document(request: Request, filename: str = Query(min_length=1, max_length=120),
                                 employee: dict = Depends(get_ready_employee)):
    """Send the raw file as the body. Anyone may upload; the uploader becomes the owner.
    Content-Type must be one of ALLOWED_SHARED_DOCUMENT_TYPES (PDF, PNG, JPG, Word, Excel, PowerPoint)."""
    content_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if content_type not in ALLOWED_SHARED_DOCUMENT_TYPES:
        raise AuthError(415, "That file type is not allowed. Use PDF, Word, Excel, PowerPoint, PNG or JPG.")
    declared_size = request.headers.get("content-length", "")
    if declared_size.isdigit() and int(declared_size) > MAXIMUM_SHARED_DOCUMENT_BYTES:
        raise AuthError(413, "The file is too large. The limit is 20 MB.")

    file_bytes = await request.body()
    if not file_bytes:
        raise AuthError(400, "The file is empty.")
    if len(file_bytes) > MAXIMUM_SHARED_DOCUMENT_BYTES:
        raise AuthError(413, "The file is too large. The limit is 20 MB.")

    safe_name = make_safe_document_filename(filename)
    storage_path = f"{employee['employee_id']}/{uuid.uuid4().hex}-{safe_name}"
    try:
        await run_in_threadpool(storage_store.upload_file, storage_store.SHARED_DOCUMENTS_BUCKET, storage_path, file_bytes, content_type)
    except Exception:
        write_log(ERROR_LOG, "Shared document upload failed", log_level=logging.ERROR, exc_info=True)
        raise HTTPException(status_code=502, detail="The document could not be saved right now. Please try again.")

    saved = await run_in_threadpool(documents_store.insert_document, {
        "owner_id": employee["employee_id"], "original_filename": filename, "storage_path": storage_path,
        "content_type": content_type, "size_bytes": len(file_bytes),
    })
    write_log(APP_LOG, f"Shared document {saved['id']} uploaded by {employee['emp_id']}")
    return {"id": saved["id"], "original_filename": saved["original_filename"], "message": "Document uploaded."}


@app.get("/documents")
def list_shared_documents(employee: dict = Depends(get_ready_employee)):
    """Everyone's file names, in one list, with my own access state on each."""
    return documents_service.list_documents(employee)


@app.get("/documents/requests/inbox")
def shared_document_requests_inbox(employee: dict = Depends(get_ready_employee)):
    """Requests waiting for a decision, across every document I own."""
    return documents_service.list_my_pending_inbox(employee)


@app.get("/documents/requests/mine")
def my_shared_document_requests(employee: dict = Depends(get_ready_employee)):
    """What happened to every access request I made."""
    return documents_service.list_my_requests(employee)


@app.get("/documents/{document_id}")
def shared_document_detail(document_id: int, employee: dict = Depends(get_ready_employee)):
    """One document's details. The owner also sees the full list of requests for it."""
    return documents_service.get_document_detail(employee, document_id)


@app.post("/documents/{document_id}/request")
def request_shared_document_access(document_id: int, employee: dict = Depends(get_ready_employee)):
    """Ask the owner for read-only access to a document that is not mine."""
    documents_service.request_access(employee, document_id)
    return {"message": "Your request was sent to the owner."}


@app.post("/documents/requests/{request_id}/decision")
def decide_shared_document_request(request_id: int, request: DocumentAccessDecisionRequest, employee: dict = Depends(get_ready_employee)):
    """The owner approves or denies one request waiting for them."""
    updated = documents_service.decide_request(employee, request_id, request.decision)
    return {"id": updated["id"], "status": updated["status"], "expires_at": updated.get("expires_at")}


@app.get("/documents/{document_id}/download-url")
def shared_document_download_url(document_id: int, employee: dict = Depends(get_ready_employee)):
    """A temporary link to the file itself, read-only. Works for the owner, or anyone with active approved access."""
    storage_path = documents_service.check_can_read(employee, document_id)
    return {"url": storage_store.create_signed_link(storage_store.SHARED_DOCUMENTS_BUCKET, storage_path),
            "valid_for_seconds": storage_store.SIGNED_LINK_SECONDS}


@app.delete("/documents/{document_id}")
async def delete_shared_document(document_id: int, employee: dict = Depends(get_ready_employee)):
    """Only the owner may delete their own document. Removes the stored file and every access request for it."""
    document = documents_service.check_can_delete(employee, document_id)
    try:
        await run_in_threadpool(storage_store.delete_file, storage_store.SHARED_DOCUMENTS_BUCKET, document["storage_path"])
    except Exception:
        write_log(ERROR_LOG, "Could not delete the shared document's stored file (the record is still removed)", log_level=logging.ERROR, exc_info=True)
    await run_in_threadpool(documents_store.delete_document, document_id)
    write_log(APP_LOG, f"Shared document {document_id} deleted by {employee['emp_id']}")
    return {"message": "Document deleted."}


# ------------------------------------------------------------------ 1-to-1 messages (open: anyone may message anyone)
@app.get("/messages/people")
def messages_people(employee: dict = Depends(get_ready_employee)):
    """Everyone I may start a conversation with. Nothing to approve - any employee may message any
    other employee, including HR, the CEO and the super admin."""
    return messages_service.list_people(employee)


@app.get("/messages/conversations")
def messages_conversations(employee: dict = Depends(get_ready_employee)):
    """My conversations with at least one message in the last 24 hours, newest first, each with
    an unread count. Older conversations are not deleted - they simply age out of this list."""
    return messages_service.list_conversations(employee)


@app.get("/messages/thread/{other_emp_id}")
def messages_thread(other_emp_id: str, employee: dict = Depends(get_ready_employee)):
    """My messages with one person from the last 24 hours, oldest first. Opening the thread marks
    it read, which is what clears that conversation's unread badge."""
    return messages_service.get_thread(employee, other_emp_id)


@app.post("/messages/send")
def messages_send(request: SendMessageRequest, employee: dict = Depends(get_ready_employee)):
    attachment = None
    if request.attachment_path:
        attachment = {
            "path": request.attachment_path,
            "filename": request.attachment_filename or request.attachment_path.rsplit("/", 1)[-1],
            "content_type": request.attachment_content_type or "application/octet-stream",
        }
    saved = messages_service.send_message(employee, request.to_emp_id, request.body, attachment)
    return saved


# async because the file arrives in the request body; the blocking upload runs in a worker thread.
@app.post("/messages/attachments")
async def upload_message_attachment(request: Request, filename: str = Query(min_length=1, max_length=120),
                                    employee: dict = Depends(get_ready_employee)):
    """Send the raw file as the body, with Content-Type application/pdf, image/png or image/jpeg.
    Returns the path to pass as attachment_path on POST /messages/send - the file is not attached
    to any message, and nobody else can read it, until that call is made."""
    content_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if content_type not in ALLOWED_MESSAGE_ATTACHMENT_TYPES:
        raise AuthError(415, "Only PDF, PNG or JPG files can be attached.")
    declared_size = request.headers.get("content-length", "")
    if declared_size.isdigit() and int(declared_size) > MAXIMUM_MESSAGE_ATTACHMENT_BYTES:
        raise AuthError(413, "The file is too large. The limit is 5 MB.")

    file_bytes = await request.body()
    if not file_bytes:
        raise AuthError(400, "The file is empty.")
    if len(file_bytes) > MAXIMUM_MESSAGE_ATTACHMENT_BYTES:
        raise AuthError(413, "The file is too large. The limit is 5 MB.")

    safe_name = make_safe_filename(filename)
    attachment_path = f"{employee['employee_id']}/{uuid.uuid4().hex}-{safe_name}"
    try:
        await run_in_threadpool(storage_store.upload_file, storage_store.DIRECT_MESSAGE_ATTACHMENTS_BUCKET, attachment_path, file_bytes, content_type)
    except Exception:
        write_log(ERROR_LOG, "Message attachment upload failed", log_level=logging.ERROR, exc_info=True)
        raise HTTPException(status_code=502, detail="The file could not be saved right now. Please try again.")
    return {"attachment_path": attachment_path, "attachment_filename": filename, "attachment_content_type": content_type}


@app.get("/messages/attachments/{message_id}/download-url")
def message_attachment_download_url(message_id: int, employee: dict = Depends(get_ready_employee)):
    """A temporary link to one message's attachment. Works for the sender or the recipient, as
    long as the message is still within the 24-hour visibility window."""
    attachment_path = messages_service.check_can_read_attachment(employee, message_id)
    return {"url": storage_store.create_signed_link(storage_store.DIRECT_MESSAGE_ATTACHMENTS_BUCKET, attachment_path),
            "valid_for_seconds": storage_store.SIGNED_LINK_SECONDS}
