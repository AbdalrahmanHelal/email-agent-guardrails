from mailguard.mailbox import Email, Mailbox, Reply
from mailguard.queue import Backoff, pick


def mail(i, conv, t):
    return Email(i, conv, "a@x.example", ("agent@x.example",), "s", "b", t)


def test_unread_is_oldest_first_and_limited():
    box = Mailbox("agent@x.example")
    for i, t in [("c", 30), ("a", 10), ("b", 20)]:
        box.deliver(mail(i, i, t))
    assert [e.id for e in box.unread()] == ["a", "b", "c"]
    assert [e.id for e in box.unread(limit=2)] == ["a", "b"]


def test_marking_read_is_the_only_way_out_of_the_queue():
    box = Mailbox("agent@x.example")
    box.deliver(mail("a", "a", 1))
    assert box.unread() and box.unread()          # still there on the next poll
    box.mark_read("a")
    assert box.unread() == []


def test_thread_includes_the_agents_own_replies_in_order():
    box = Mailbox("agent@x.example")
    box.deliver(mail("a", "c1", 1))
    box.deliver(mail("b", "c1", 5))
    box.deliver(mail("z", "c2", 3))
    box.send(Reply("a", ("a@x.example",), (), "RE", "answer"))
    kinds = [getattr(m, "id", "reply") for m in box.thread("c1")]
    assert kinds == ["a", "reply", "b"]


def test_pick_never_starts_an_email_twice():
    e = [mail("a", "c1", 1)]
    assert pick(e, {"a": "c1"}, Backoff(), 0) == []


def test_pick_follow_up_waits_for_its_conversation():
    e = [mail("a", "c1", 1), mail("b", "c1", 2), mail("c", "c2", 3)]
    assert [x.id for x in pick(e, {}, Backoff(), 0, slots=3)] == ["a", "c"]
    assert [x.id for x in pick(e[1:], {"a": "c1"}, Backoff(), 0, slots=3)] == ["c"]


def test_pick_respects_slots():
    e = [mail(str(i), str(i), i) for i in range(5)]
    assert len(pick(e, {}, Backoff(), 0, slots=2)) == 2
    assert len(pick(e, {"x": "cx"}, Backoff(), 0, slots=2)) == 1


def test_backoff_doubles_and_caps():
    b = Backoff()
    assert [b.fail("a", 0) for _ in range(7)] == [60, 120, 240, 480, 960, 1800, 1800]


def test_backoff_blocks_until_time_then_clears():
    b = Backoff()
    b.fail("a", 100)
    assert not b.ready("a", 159) and b.ready("a", 160)
    assert pick([mail("a", "c", 1)], {}, b, 120) == []
    b.clear("a")
    assert b.failures("a") == 0 and b.ready("a", 0)
