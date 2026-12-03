"""Tests for app/assistant.py. Claude (router and answer) and the document search are replaced by fakes."""
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from app.rag.answer import assistant as assistant
from app.hr.attendance import service as attendance_service
from app.hr.leave import service as leave_service
from app.hr.superadmin import service as superadmin_service
from app.hr.wfh import service as wfh_service
from fakes import FakeDatabase

TODAY = date(2026, 11, 7)
EMPLOYEE = {"employee_id": 3, "emp_id": "EMP003", "role": "employee"}
SUPERADMIN = {"employee_id": 8, "emp_id": "EMP008", "role": "superadmin"}


def tool_message(name, **arguments):
    return {"tool_calls": [{"function": {"name": name, "arguments": json.dumps(arguments)}}]}


@pytest.fixture
def chat(monkeypatch):
    """Returns a function: chat("message", router_reply) sends one message with the router answering router_reply."""
    monkeypatch.setattr(leave_service, "get_today", lambda: TODAY)
    database = FakeDatabase().install(monkeypatch)
    state = {"router_reply": {"content": "Hello!"}, "claude_messages": []}

    monkeypatch.setattr(assistant, "call_router", lambda question, history=None: state["router_reply"])
    monkeypatch.setattr(assistant, "answer_question", lambda question: {
        "question": question, "rewritten_question": question, "answer": "Policy answer [1].", "answerable": True,
        "sources": [{"number": 1, "chunk_id": "c1", "doc_id": "HR-LEAVE-001"}]})
    monkeypatch.setattr(assistant, "search_chunks", lambda question, count: [{
        "chunk_id": "c1", "doc_id": "HR-LEAVE-001", "title": "Leave Policy", "section": "2", "version": "1", "effective_date": None,
        "text": "Casual leave is 8 days per year."}])

    def fake_call_claude(model, messages, max_tokens, temperature=0.0, system=None):
        state["claude_messages"].append(messages[-1]["content"])
        return "You have 3 casual days left out of 8 [1]."
    monkeypatch.setattr(assistant, "call_claude", fake_call_claude)

    def send(message, router_reply=None, employee=EMPLOYEE):
        if router_reply is not None:
            state["router_reply"] = router_reply
        return assistant.answer_chat_message(employee, message)

    send.database = database
    send.state = state
    return send


def test_a_policy_question_uses_the_documents_only(chat):
    reply = chat("How many casual leaves?", tool_message("search_policy"))
    assert reply["answer"] == "Policy answer [1]."
    assert reply["pending_action"] is None


def test_a_greeting_gets_the_models_short_reply(chat):
    reply = chat("hey", {"content": "Hello! How can I help?"})
    assert reply["answer"] == "Hello! How can I help?"
    assert reply["sources"] == []


def test_the_balance_mixes_my_numbers_with_the_policy(chat):
    chat.database.add_leave(3, "casual", "2026-06-01", "2026-06-04", 4, status="approved")
    chat.database.add_leave(3, "casual", "2026-04-06", "2026-04-06", 1, status="pending")
    reply = chat("how many casual leaves do I have left?", tool_message("get_leave_balance"))
    data_sent_to_the_model = chat.state["claude_messages"][-1]
    assert "Casual Leave: 8 days per year, used 4, waiting for approval 1, remaining 3." in data_sent_to_the_model
    # Maternity is per_request, so it is not in the TOTAL: 8+12=20 allowed, 3+12=15 remaining.
    assert ("TOTAL leave days left: 15 of 20 (Casual Leave + Sick Leave). "
            "Maternity leave is never part of this total. Work from home is not leave and has no balance.") in data_sent_to_the_model
    assert "Maternity Leave (separate, not part of the total): up to 90 days for female employees" in data_sent_to_the_model
    assert "110" not in data_sent_to_the_model
    assert "Casual leave is 8 days per year." in data_sent_to_the_model                 # the policy text is there too
    assert reply["sources"][0]["doc_id"] == "HR-LEAVE-001"                                # cited, so it is shown


def test_my_pending_leaves_are_listed(chat):
    chat.database.add_leave(3, "sick", "2026-11-12", "2026-11-12", 1, status="pending")
    chat("which leaves are pending?", tool_message("list_my_leaves", status="pending"))
    assert "Sick Leave on Thu, 12 Nov 2026 (full day) - status: pending" in chat.state["claude_messages"][-1]


def test_the_answer_still_works_when_the_document_search_fails(chat, monkeypatch):
    def broken_search(question, count):
        raise RuntimeError("embedding service down")
    monkeypatch.setattr(assistant, "search_chunks", broken_search)
    reply = chat("my balance", tool_message("get_leave_balance"))
    assert "3 casual days" in reply["answer"]


# ------------------------------------------------------------------ apply with "reply yes"
APPLY = dict(leave_type="casual", start_date="2026-11-10", end_date="2026-11-10", day_type="full")


def test_apply_asks_for_confirmation_and_saves_nothing_yet(chat):
    reply = chat("Apply leave for 10th Nov, 2026 for full day", tool_message("apply_leave", **APPLY))
    assert "Casual Leave on Tue, 10 Nov 2026 (full day)" in reply["answer"]
    assert "Please upload related document(Optional)." in reply["answer"]
    assert "Reply yes to confirm" in reply["answer"]
    assert reply["pending_action"]["allows_document"] is True
    assert chat.database.leave_requests == []


def test_yes_saves_the_leave_and_names_the_approver(chat):
    chat("Apply leave for 10th Nov, 2026", tool_message("apply_leave", **APPLY))
    reply = chat("Yes", {"content": "should not be asked"})
    assert "sent to the super admin for approval" in reply["answer"]
    assert len(chat.database.leave_requests) == 1
    assert chat.database.leave_requests[0]["status"] == "pending"


def test_a_second_yes_does_not_apply_twice(chat):
    chat("apply", tool_message("apply_leave", **APPLY))
    chat("yes")
    chat("yes", {"content": "Nothing to confirm."})
    assert len(chat.database.leave_requests) == 1


def test_no_cancels_the_waiting_request(chat):
    chat("apply", tool_message("apply_leave", **APPLY))
    reply = chat("no")
    assert "Nothing was changed" in reply["answer"]
    assert chat.database.leave_requests == []


def test_an_expired_request_is_not_applied(chat):
    chat("apply", tool_message("apply_leave", **APPLY))
    chat.database.actions[0]["expires_at"] = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    reply = chat("yes")
    assert "expired" in reply["answer"]
    assert chat.database.leave_requests == []


def test_a_new_apply_replaces_the_old_waiting_one(chat):
    chat("apply", tool_message("apply_leave", **APPLY))
    chat("apply again", tool_message("apply_leave", **dict(APPLY, start_date="2026-11-11", end_date="2026-11-11")))
    waiting = [a for a in chat.database.actions if a["status"] == "waiting"]
    assert len(waiting) == 1 and waiting[0]["payload"]["start_date"] == "2026-11-11"


def test_a_document_attached_before_yes_is_saved_with_the_leave(chat):
    reply = chat("apply sick", tool_message("apply_leave", **dict(APPLY, leave_type="sick")))
    leave_service.attach_document_to_action(chat.database.employees[3], reply["pending_action"]["id"], "3/note.pdf")
    chat("yes")
    assert chat.database.leave_requests[0]["document_path"] == "3/note.pdf"


def test_other_messages_while_waiting_do_not_lose_the_request(chat):
    chat("apply", tool_message("apply_leave", **APPLY))
    chat("what is the notice period?", tool_message("search_policy"))
    chat("yes")
    assert len(chat.database.leave_requests) == 1


def test_confirmation_checks_the_rules_again(chat):
    chat("apply", tool_message("apply_leave", **APPLY))
    chat.database.add_leave(3, "sick", "2026-11-10", "2026-11-10", 1, status="approved")      # something else took the date meanwhile
    reply = chat("yes")
    assert "overlaps" in reply["answer"]
    assert [r["leave_type"] for r in chat.database.leave_requests] == ["sick"]


def test_a_broken_rule_is_a_normal_reply(chat):
    reply = chat("leave on Saturday", tool_message("apply_leave", **dict(APPLY, start_date="2026-11-14", end_date="2026-11-14")))
    assert "weekend or a company holiday" in reply["answer"]
    assert reply["pending_action"] is None


def test_maternity_cannot_be_applied_in_the_chat(chat):
    reply = chat("apply maternity", tool_message("apply_leave", **dict(APPLY, leave_type="maternity")))
    assert "cannot be applied in the chat" in reply["answer"]


def test_missing_details_get_an_example_and_no_guessing(chat):
    for arguments in ({"leave_type": "", "start_date": "2026-11-10"}, {"leave_type": "casual", "start_date": ""}):
        reply = chat("apply leave", tool_message("apply_leave", **arguments))
        assert "for example: Apply casual leave for 10 Nov 2026" in reply["answer"]
    assert chat.database.actions == []


def test_a_garbled_date_from_the_model_is_explained(chat):
    reply = chat("apply", tool_message("apply_leave", **dict(APPLY, start_date="next tuesday")))
    assert "could not read the start date" in reply["answer"]


def test_broken_tool_arguments_do_not_crash(chat):
    reply = chat("apply", {"tool_calls": [{"function": {"name": "apply_leave", "arguments": "{not json"}}]})
    assert "for example" in reply["answer"]


# ------------------------------------------------------------------ cancel
def test_cancel_by_date_asks_then_cancels(chat):
    leave = chat.database.add_leave(3, "casual", "2026-11-20", "2026-11-20", 1, status="pending")
    reply = chat("cancel my leave on 20 Nov", tool_message("cancel_leave", start_date="2026-11-20"))
    assert "Cancel Casual Leave on Fri, 20 Nov 2026" in reply["answer"]
    assert reply["pending_action"]["allows_document"] is False
    assert leave["status"] == "pending"                                                       # nothing happens before "yes"
    assert "was cancelled" in chat("yes")["answer"]
    assert leave["status"] == "cancelled"


def test_cancel_without_details_asks_which_one(chat):
    reply = chat("cancel my leave", tool_message("cancel_leave"))
    assert "Which leave do you want to cancel?" in reply["answer"]


def test_nobody_can_cancel_someone_elses_leave_through_the_model(chat):
    other = chat.database.add_leave(4, "casual", "2026-11-20", "2026-11-20", 1, status="pending")
    reply = chat("cancel leave", tool_message("cancel_leave", leave_id=other["id"]))
    assert "could not find that leave" in reply["answer"]
    assert chat.database.actions == []


def test_an_empty_message_is_refused(chat):
    with pytest.raises(ValueError):
        chat("   ")


# ------------------------------------------------------------------ the super admin's own chat tools
def test_pending_approvals_lists_everyone_waiting(chat):
    chat.database.add_leave(3, "casual", "2026-11-20", "2026-11-20", 1, status="pending")
    reply = chat("what is waiting for approval?", tool_message("list_pending_approvals"), employee=SUPERADMIN)
    assert "Ananya Das" in reply["answer"]
    assert "Reply, for example: Approve #" in reply["answer"]


def test_pending_approvals_is_empty_when_nothing_waits(chat):
    reply = chat("what is waiting for approval?", tool_message("list_pending_approvals"), employee=SUPERADMIN)
    assert reply["answer"] == "No leave or work from home requests are waiting for a decision."


def test_pending_approvals_is_refused_to_a_regular_employee(chat):
    reply = chat("what is waiting for approval?", tool_message("list_pending_approvals"))
    assert "Only the super admin" in reply["answer"]


def test_decide_leave_approves_after_yes(chat):
    leave = chat.database.add_leave(4, "casual", "2026-11-20", "2026-11-20", 1, status="pending")
    reply = chat(f"approve #{leave['id']}", tool_message("decide_leave", leave_id=leave["id"], decision="approved", note=""),
                 employee=SUPERADMIN)
    assert "Reply yes to confirm" in reply["answer"]
    assert leave["status"] == "pending"                                       # nothing happens before "yes"
    reply = chat("yes", employee=SUPERADMIN)
    assert "was approved" in reply["answer"]
    assert leave["status"] == "approved"


def test_decide_leave_rejecting_needs_a_reason(chat):
    leave = chat.database.add_leave(4, "casual", "2026-11-20", "2026-11-20", 1, status="pending")
    reply = chat(f"reject #{leave['id']}", tool_message("decide_leave", leave_id=leave["id"], decision="rejected", note=""),
                 employee=SUPERADMIN)
    assert "tell me the reason" in reply["answer"]
    assert chat.database.actions == []


def test_decide_leave_rejects_with_a_reason_after_yes(chat):
    leave = chat.database.add_leave(4, "casual", "2026-11-20", "2026-11-20", 1, status="pending")
    chat(f"reject #{leave['id']}", tool_message("decide_leave", leave_id=leave["id"], decision="rejected", note="team needs cover"),
         employee=SUPERADMIN)
    reply = chat("yes", employee=SUPERADMIN)
    assert "was rejected" in reply["answer"]
    assert leave["status"] == "rejected"


def test_decide_leave_is_refused_to_a_regular_employee(chat):
    leave = chat.database.add_leave(4, "casual", "2026-11-20", "2026-11-20", 1, status="pending")
    reply = chat(f"approve #{leave['id']}", tool_message("decide_leave", leave_id=leave["id"], decision="approved", note=""))
    assert "Only the super admin" in reply["answer"]
    assert leave["status"] == "pending"


def test_apply_leave_for_person_previews_then_saves(chat, monkeypatch):
    person = {"id": 4, "emp_id": "EMP004", "full_name": "Karan Mehta"}
    monkeypatch.setattr(superadmin_service, "find_person", lambda text: person if text == "EMP004" else None)
    calls = []
    monkeypatch.setattr(superadmin_service, "apply_leave",
                        lambda *args: calls.append(args) or {"message": "Casual Leave for Karan Mehta (1 days) was saved and approved."})
    reply = chat("apply casual leave for EMP004 on 10 Nov 2026",
                tool_message("apply_leave_for_person", person="EMP004", leave_type="casual",
                             start_date="2026-11-10", end_date="2026-11-10", day_type="full", reason=""),
                employee=SUPERADMIN)
    assert "Apply and approve Casual Leave on Tue, 10 Nov 2026" in reply["answer"]
    assert "Reply yes to confirm" in reply["answer"]
    reply = chat("yes", employee=SUPERADMIN)
    assert "was saved and approved" in reply["answer"]
    assert len(calls) == 1


def test_apply_leave_for_person_is_refused_to_a_regular_employee(chat):
    reply = chat("apply casual leave for EMP004 on 10 Nov 2026",
                tool_message("apply_leave_for_person", person="EMP004", leave_type="casual",
                             start_date="2026-11-10", end_date="2026-11-10", day_type="full", reason=""))
    assert "Only the super admin" in reply["answer"]


def test_apply_leave_for_person_with_an_unknown_person(chat, monkeypatch):
    monkeypatch.setattr(superadmin_service, "find_person", lambda text: None)
    reply = chat("apply casual leave for EMP999 on 10 Nov 2026",
                tool_message("apply_leave_for_person", person="EMP999", leave_type="casual",
                             start_date="2026-11-10", end_date="2026-11-10", day_type="full", reason=""),
                employee=SUPERADMIN)
    assert "could not find an active employee" in reply["answer"]


def test_set_attendance_for_person_previews_then_saves(chat, monkeypatch):
    person = {"id": 4, "emp_id": "EMP004", "full_name": "Karan Mehta"}
    monkeypatch.setattr(superadmin_service, "find_person", lambda text: person if text == "EMP004" else None)
    calls = []
    monkeypatch.setattr(superadmin_service, "mark_attendance",
                        lambda *args: calls.append(args) or {"message": "Attendance of Karan Mehta on 2026-11-10 was saved."})
    reply = chat("mark EMP004 present on 10 Nov 2026, check-in 09:15",
                tool_message("set_attendance_for_person", person="EMP004", work_date="2026-11-10",
                             check_in_time="09:15", check_out_time=""),
                employee=SUPERADMIN)
    assert "Set check-in 09:15 for Karan Mehta (EMP004) on 2026-11-10" in reply["answer"]
    reply = chat("yes", employee=SUPERADMIN)
    assert "was saved" in reply["answer"]
    assert len(calls) == 1


def test_set_attendance_for_person_needs_a_time(chat, monkeypatch):
    monkeypatch.setattr(superadmin_service, "find_person", lambda text: {"id": 4, "emp_id": "EMP004", "full_name": "Karan Mehta"})
    reply = chat("mark EMP004 present",
                tool_message("set_attendance_for_person", person="EMP004", work_date="", check_in_time="", check_out_time=""),
                employee=SUPERADMIN)
    assert "the check-in time, the check-out time, or both" in reply["answer"]


def test_set_attendance_for_person_is_refused_to_a_regular_employee(chat):
    reply = chat("mark EMP004 present, check-in 09:15",
                tool_message("set_attendance_for_person", person="EMP004", work_date="", check_in_time="09:15", check_out_time=""))
    assert "Only the super admin" in reply["answer"]


# ------------------------------------------------------------------ the 7:30pm checkout prompt
def test_checkout_prompt_checks_out_on_yes(chat, monkeypatch):
    chat.database.create_pending_action(3, attendance_service.CHECKOUT_PROMPT_ACTION, {"work_date": "2026-11-07"},
                                        "Do you want to check out now?")
    monkeypatch.setattr(attendance_service, "read_settings", lambda: {"fake": True})
    monkeypatch.setattr(attendance_service, "get_now", lambda: datetime(2026, 11, 7, 13, 0, tzinfo=timezone.utc))
    write_day_calls = []
    monkeypatch.setattr(attendance_service, "write_day",
                        lambda *args: write_day_calls.append(args) or {"check_out_at": "2026-11-07T13:00:00+00:00"})
    monkeypatch.setattr(attendance_service, "format_clock", lambda value: "18:30")
    reply = chat("yes")
    assert "checked out for today at 18:30" in reply["answer"]
    assert write_day_calls[0][0] == 3                                         # employee_row["id"]
    assert write_day_calls[0][1] == "2026-11-07"                              # the work_date from the prompt's payload


def test_checkout_prompt_no_changes_nothing(chat):
    chat.database.create_pending_action(3, attendance_service.CHECKOUT_PROMPT_ACTION, {"work_date": "2026-11-07"},
                                        "Do you want to check out now?")
    reply = chat("no")
    assert "Nothing was changed" in reply["answer"]


# ------------------------------------------------------------------ the company holiday calendar
@pytest.fixture
def holidays(monkeypatch):
    """The company calendar, as the holidays table would return it (oldest first). TODAY is 2026-11-07."""
    rows = [{"holiday_date": "2026-01-26", "name": "Republic Day"},
            {"holiday_date": "2026-11-07", "name": "Founders Day"},
            {"holiday_date": "2026-11-09", "name": "Diwali"},
            {"holiday_date": "2026-12-25", "name": "Christmas"},
            {"holiday_date": "2027-01-01", "name": "New Year"}]
    state = {"rows": rows}
    monkeypatch.setattr(attendance_service.attendance_store, "list_all_holidays", lambda: state["rows"])
    return state


def test_holidays_next_is_read_from_the_calendar_not_the_policy(chat, holidays):
    holidays["rows"] = [row for row in holidays["rows"] if row["holiday_date"] > "2026-11-07"]
    reply = chat("next upcoming holiday", tool_message("get_holidays", which="next", month=""))
    assert reply["answer"] == "The next company holiday is Diwali on Monday, 9 November 2026 (in 2 days)."
    assert reply["sources"] == [] and reply["pending_action"] is None


def test_holidays_next_says_so_when_today_is_a_holiday(chat, holidays):
    reply = chat("is today a holiday?", tool_message("get_holidays", which="next"))
    assert reply["answer"] == "Today is a company holiday: Founders Day."


def test_holidays_next_with_nothing_given_defaults_to_the_next_one(chat, holidays):
    holidays["rows"] = [{"holiday_date": "2026-11-08", "name": "Bhai Dooj"}]
    reply = chat("next holiday", tool_message("get_holidays"))
    assert reply["answer"] == "The next company holiday is Bhai Dooj on Sunday, 8 November 2026 (tomorrow)."


def test_holidays_upcoming_lists_what_is_still_to_come(chat, holidays):
    reply = chat("which holidays are left this year?", tool_message("get_holidays", which="upcoming"))
    lines = reply["answer"].splitlines()
    assert lines[0] == "Upcoming company holidays:"
    assert lines[1:] == ["- Saturday, 7 November 2026: Founders Day (today)",
                         "- Monday, 9 November 2026: Diwali (in 2 days)",
                         "- Friday, 25 December 2026: Christmas (in 48 days)",
                         "- Friday, 1 January 2027: New Year (in 55 days)"]


def test_holidays_all_lists_the_whole_calendar_including_past_days(chat, holidays):
    reply = chat("show the holiday list", tool_message("get_holidays", which="all"))
    assert reply["answer"].splitlines()[0] == "Company holidays:"
    assert "- Monday, 26 January 2026: Republic Day" in reply["answer"]
    assert reply["answer"].count("\n- ") == 5


def test_holidays_of_one_month(chat, holidays):
    reply = chat("holidays in december", tool_message("get_holidays", which="upcoming", month="2026-12"))
    assert reply["answer"] == "Company holidays in December 2026:\n- Friday, 25 December 2026: Christmas"
    reply = chat("holidays in march", tool_message("get_holidays", month="2027-03"))
    assert reply["answer"] == "There are no company holidays in March 2027."


def test_a_garbled_month_from_the_model_is_explained(chat, holidays):
    for bad in ("december", "2026-13", "2026/12", "2026-1-2"):
        reply = chat("holidays in december", tool_message("get_holidays", month=bad))
        assert reply["answer"] == "Please tell me the month like this: 2026-12."


def test_holidays_with_an_empty_calendar(chat, holidays):
    holidays["rows"] = []
    assert "no upcoming company holidays" in chat("next holiday", tool_message("get_holidays", which="next"))["answer"]
    assert "No company holidays have been added" in chat("all holidays", tool_message("get_holidays", which="all"))["answer"]


def test_holidays_after_the_last_one_has_passed(chat, holidays):
    holidays["rows"] = [{"holiday_date": "2026-01-26", "name": "Republic Day"}]
    assert "no upcoming company holidays" in chat("next holiday", tool_message("get_holidays", which="upcoming"))["answer"]


def test_every_role_may_ask_for_the_holidays(chat, holidays):
    for role in ("employee", "pm", "hr", "ceo", "superadmin"):
        person = {"employee_id": 3, "emp_id": "EMP003", "role": role}
        reply = chat("next holiday", tool_message("get_holidays", which="next"), employee=person)
        assert reply["answer"].startswith("Today is a company holiday") or "next company holiday" in reply["answer"]


def test_the_router_is_told_about_the_holiday_tool():
    names = [tool["name"] for tool in assistant.ROUTER_TOOLS]
    assert "get_holidays" in names
    assert "get_holidays" in assistant.ROUTER_SYSTEM_PROMPT
    assert "never use search_policy" in assistant.ROUTER_SYSTEM_PROMPT


# ------------------------------------------------------------------ work from home in the chat (not leave)
def test_apply_wfh_asks_for_a_yes_and_saves_a_pending_wfh_request_not_a_leave(chat):
    reply = chat("work from home on 10 Nov", tool_message("apply_wfh", start_date="2026-11-10", end_date="2026-11-10", day_type="full", reason="plumber"))
    assert "Work From Home on Tue, 10 Nov 2026" in reply["answer"] and "Reply yes to confirm" in reply["answer"]
    assert reply["pending_action"]["action_type"] == wfh_service.APPLY_WFH_ACTION
    assert chat.database.wfh_requests == []                                       # nothing is saved before "yes"
    reply = chat("yes")
    assert "sent to the super admin for approval" in reply["answer"]
    assert [(row["status"], row["reason"]) for row in chat.database.wfh_requests] == [("pending", "plumber")]
    assert chat.database.leave_requests == []


def test_apply_wfh_without_a_date_shows_an_example(chat):
    reply = chat("can I work from home", tool_message("apply_wfh", start_date=""))
    assert "for example: Work from home on" in reply["answer"]
    assert chat.database.actions == []


def test_apply_wfh_with_a_broken_rule_is_a_normal_answer(chat):
    reply = chat("work from home on Saturday", tool_message("apply_wfh", start_date="2026-11-14"))
    assert "weekend or a company holiday" in reply["answer"]
    assert chat.database.actions == []


def test_the_super_admin_has_no_wfh_of_its_own_in_the_chat(chat):
    reply = chat("work from home on 10 Nov", tool_message("apply_wfh", start_date="2026-11-10"), employee=SUPERADMIN)
    assert "no work from home of its own" in reply["answer"]


def test_my_wfh_requests_are_listed_as_plain_text(chat):
    chat.database.add_wfh(3, "2026-11-10", "2026-11-10", 1, status="pending")
    chat.database.add_wfh(3, "2026-11-02", "2026-11-02", 1, status="approved")
    reply = chat("my wfh requests", tool_message("list_my_wfh", status="any"))
    assert reply["answer"].startswith("Work from home requests (newest first):")
    assert "status: pending" in reply["answer"] and "status: approved" in reply["answer"]
    assert "No pending" not in reply["answer"]
    reply = chat("my approved wfh", tool_message("list_my_wfh", status="rejected"))
    assert reply["answer"] == "No rejected work from home requests found."


def test_pending_approvals_lists_wfh_next_to_leave_with_its_own_number(chat):
    chat.database.add_leave(3, "casual", "2026-11-20", "2026-11-20", 1, status="pending")
    wfh = chat.database.add_wfh(4, "2026-11-23", "2026-11-23", 1, status="pending")
    reply = chat("what is waiting for approval?", tool_message("list_pending_approvals"), employee=SUPERADMIN)
    assert "Ananya Das" in reply["answer"] and f"WFH #{wfh['id']} Karan Mehta" in reply["answer"]
    assert "Approve WFH #5" in reply["answer"]


def test_only_wfh_waiting_is_listed_too(chat):
    chat.database.add_wfh(4, "2026-11-23", "2026-11-23", 1, status="pending")
    reply = chat("what is waiting for approval?", tool_message("list_pending_approvals"), employee=SUPERADMIN)
    assert "WFH #" in reply["answer"] and "No leave or work from home" not in reply["answer"]


def test_decide_wfh_approves_after_yes_and_never_touches_leave_with_the_same_number(chat):
    wfh = chat.database.add_wfh(4, "2026-11-23", "2026-11-23", 1, status="pending")
    leave = chat.database.add_leave(3, "casual", "2026-11-20", "2026-11-20", 1, status="pending")
    reply = chat(f"approve WFH #{wfh['id']}", tool_message("decide_wfh", wfh_id=wfh["id"], decision="approved", note=""), employee=SUPERADMIN)
    assert "Approve work from home request" in reply["answer"] and "Reply yes to confirm" in reply["answer"]
    assert wfh["status"] == "pending"
    reply = chat("yes", employee=SUPERADMIN)
    assert "Work from home request" in reply["answer"] and "was approved" in reply["answer"]
    assert wfh["status"] == "approved" and leave["status"] == "pending"


def test_decide_wfh_rejecting_needs_a_reason_and_a_regular_employee_is_refused(chat):
    wfh = chat.database.add_wfh(4, "2026-11-23", "2026-11-23", 1, status="pending")
    reply = chat("reject WFH 1", tool_message("decide_wfh", wfh_id=wfh["id"], decision="rejected", note=""), employee=SUPERADMIN)
    assert "tell me the reason" in reply["answer"] and chat.database.actions == []
    reply = chat("approve WFH", tool_message("decide_wfh", wfh_id=wfh["id"], decision="approved", note=""))
    assert "Only the super admin" in reply["answer"] and wfh["status"] == "pending"


def test_apply_wfh_for_person_previews_then_saves(chat, monkeypatch):
    person = {"id": 4, "emp_id": "EMP004", "full_name": "Karan Mehta", "role": "employee"}
    monkeypatch.setattr(superadmin_service, "find_person", lambda text: person if text == "EMP004" else None)
    calls = []
    monkeypatch.setattr(superadmin_service, "apply_wfh",
                        lambda *args: calls.append(args) or {"message": "Work From Home for Karan Mehta (1 days) was saved and approved."})
    reply = chat("work from home for EMP004 on 10 Nov 2026",
                 tool_message("apply_wfh_for_person", person="EMP004", start_date="2026-11-10", end_date="2026-11-10", day_type="full", reason=""),
                 employee=SUPERADMIN)
    assert "Apply and approve Work From Home on Tue, 10 Nov 2026" in reply["answer"] and "Reply yes to confirm" in reply["answer"]
    assert calls == []
    reply = chat("yes", employee=SUPERADMIN)
    assert "was saved and approved" in reply["answer"] and len(calls) == 1


def test_apply_wfh_for_person_is_refused_to_a_regular_employee_and_needs_a_known_person(chat, monkeypatch):
    reply = chat("work for EMP004 on 10 Nov", tool_message("apply_wfh_for_person", person="EMP004", start_date="2026-11-10"))
    assert "Only the super admin" in reply["answer"]
    monkeypatch.setattr(superadmin_service, "find_person", lambda text: None)
    reply = chat("work for EMP999 on 10 Nov", tool_message("apply_wfh_for_person", person="EMP999", start_date="2026-11-10"), employee=SUPERADMIN)
    assert "could not find an active employee" in reply["answer"]
