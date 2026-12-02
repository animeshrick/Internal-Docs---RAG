"""Tests for read_all_rows (app/core/supabase.py): a long list must come back whole, not cut at one page."""
from app.core import supabase


def install_pages(monkeypatch, pages):
    """read_rows answers with the given pages one after another and remembers what it was asked."""
    asked = []

    def fake_read_rows(table_name, params, action_description):
        asked.append((params["offset"], params["limit"]))
        return pages[len(asked) - 1]

    monkeypatch.setattr(supabase, "read_rows", fake_read_rows)
    return asked


def test_it_keeps_asking_until_a_page_is_short(monkeypatch):
    asked = install_pages(monkeypatch, [list(range(1000)), list(range(1000)), list(range(250))])
    rows = supabase.read_all_rows("attendance", {"order": "id.asc"}, "Reading")
    assert len(rows) == 2250
    assert asked == [(0, 1000), (1000, 1000), (2000, 1000)]


def test_a_short_first_page_is_one_request(monkeypatch):
    asked = install_pages(monkeypatch, [list(range(40))])
    assert len(supabase.read_all_rows("attendance", {"order": "id.asc"}, "Reading")) == 40
    assert asked == [(0, 1000)]


def test_an_exact_multiple_of_the_page_size_ends_on_an_empty_page(monkeypatch):
    asked = install_pages(monkeypatch, [list(range(1000)), []])
    assert len(supabase.read_all_rows("attendance", {"order": "id.asc"}, "Reading")) == 1000
    assert asked == [(0, 1000), (1000, 1000)]


def test_the_given_filters_are_passed_on(monkeypatch):
    received = []
    monkeypatch.setattr(supabase, "read_rows", lambda table_name, params, action_description: received.append(params) or [])
    supabase.read_all_rows("attendance", {"select": "*", "order": "id.asc"}, "Reading")
    assert received[0]["select"] == "*" and received[0]["order"] == "id.asc"
