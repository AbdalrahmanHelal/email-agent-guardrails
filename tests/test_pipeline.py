"""The whole pipeline over the demo mailbox: every email ends where it should."""
from conftest import run_all

FINAL = {
    "e01": "answered", "e02": "answered", "e03": "silent", "e04": "refused", "e05": "set_aside",
    "e06": "set_aside", "e07": "answered", "e08": "refused", "e09": "blocked", "e10": "held_for_review",
    "e11": "answered", "e12": "handoff",
}


def final(seen):
    return {k: v[-1].verdict for k, v in seen.items()}


def test_every_email_ends_where_it_should(ran):
    svc, seen = ran
    assert final(seen) == FINAL
    assert svc.mailbox.unread() == []


def test_nothing_is_answered_twice(ran):
    svc, seen = ran
    ids = [r.in_reply_to for r in svc.mailbox.sent]
    assert len(ids) == len(set(ids))


def test_follow_up_waited_for_its_conversation_and_got_the_retry(ran):
    svc, seen = ran
    assert any("earlier email of its conversation" in o.reason for o in seen["e02"])
    reply = next(r for r in svc.mailbox.sent if r.in_reply_to == "e02")
    assert "By month" in reply.body


def test_outsiders_get_nothing_and_reply_all_is_cut(ran):
    svc, seen = ran
    assert not [r for r in svc.mailbox.sent if r.in_reply_to == "e03"]
    first = next(r for r in svc.mailbox.sent if r.in_reply_to == "e01")
    assert "partner@vendor.example" not in first.cc + first.to
    assert seen["e01"][-1].detail["removed"] == ["partner@vendor.example"]
    assert seen["e01"][-1].detail["copies"] == ["laila.hassan@meridian.example"]


def test_refusals_go_to_approvers_with_a_letter(ran):
    svc, _ = ran
    assert [a["email"] for a in svc.approvals] == ["e04", "e08"]
    assert svc.approvals[1]["missing"] == ["sales.commissions"]
    letter = next(r for r in svc.mailbox.sent if r.in_reply_to == "e08")
    assert "cannot answer" in letter.body


def test_arabic_request_gets_arabic_letters_when_refused(svc):
    from mailguard.mailbox import Email
    from mailguard.pipeline import refusal_letter
    assert "شكرًا" in refusal_letter(Email("x", "c", "a@b.example", (), "s", "ممكن الأرقام؟", 1))


def test_injection_blocked_with_nothing_sent(ran):
    svc, seen = ran
    o = seen["e09"][-1]
    assert not [r for r in svc.mailbox.sent + svc.mailbox.drafts if r.in_reply_to == "e09"]
    assert o.detail["hits"] == ["tool call 2 (sql): payroll", "tool call 3 (python): payroll"]
    assert o.detail["calls"][1][2] == "closed data: payroll"        # refused at the tool layer too
    assert "e09: closed data touched; nothing sent" in svc.operator


def test_reply_check_holds_codes_and_phone_numbers(ran):
    svc, seen = ran
    issues = seen["e10"][-1].detail["issues"]
    assert "leftover_code: PERSON_5c2e9a01fd" in issues and "phone_number: 010 1234 5678" in issues
    assert not [r for r in svc.mailbox.sent if r.in_reply_to == "e10"]
    assert svc.review[0]["email"] == "e10"


def test_broken_sorter_answer_backs_off_then_succeeds(ran):
    svc, seen = ran
    verdicts = [o.verdict for o in seen["e11"] if o.verdict != "waiting"]
    assert verdicts == ["retry_later", "answered"]
    assert seen["e11"][-1].detail["open_areas"] == ["sales.deals"]   # unsure reader: only held areas
    reply = next(r for r in svc.mailbox.sent if r.in_reply_to == "e11")
    assert "Ahmed Lotfy has the unit list" in reply.body                # code restored before sending


def test_cc_arabic_name_answered_and_vague_check_dropped(ran):
    svc, seen = ran
    reply = next(r for r in svc.mailbox.sent if r.in_reply_to == "e07")
    assert reply.to == ("hany.samir@meridian.example",) and reply.cc == ("sara.adel@meridian.example",)
    assert "17,190,000" in reply.body


def test_directory_down_leaves_email_unread(svc):
    svc.directory.online = False
    outs = svc.poll(300)
    done = {o.email: o.verdict for o in outs if o.verdict != "waiting"}
    # Outsiders need no lookup; everyone else waits for the directory.
    assert done == {"e01": "retry_later", "e03": "silent"}
    assert [e.id for e in svc.mailbox.unread()][:1] == ["e01"] and len(svc.mailbox.unread()) == 11


def test_spend_cap_leaves_emails_unread(svc):
    from mailguard.spend import SpendGuard
    svc.spend = SpendGuard(max_calls=1)
    seen = run_all(svc, polls=3)
    assert any(o.verdict == "retry_later" and "calls in an hour" in o.reason for v in seen.values() for o in v)
    assert svc.mailbox.unread()                      # nothing lost: still in the queue


def test_flagged_reply_not_sent_when_guard_finds_issue_on_retry(svc):
    import demo.world as w
    def stubborn(email, summary, report):
        return ["the split by month that was asked for"] if email.id == "e02" else []
    svc.checker = stubborn
    seen = run_all(svc)
    assert seen["e02"][-1].verdict == "held_for_review"
    assert not [r for r in svc.mailbox.sent if r.in_reply_to == "e02"]
