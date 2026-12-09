import pytest

from mailguard.access import DirectoryUnavailable, gate, resolve_sender, second_pass

D = "meridian.example"
SALES = frozenset({"sales.deals", "sales.commissions"})


def test_outsider_gets_no_reply_at_all(directory):
    assert gate("partner@vendor.example", directory).verdict == "silent"


def test_lookalike_domain_is_outside(directory):
    assert gate(f"sara.adel@{D}.evil.example", directory).verdict == "silent"
    assert gate(f"sara.adel@x{D}", directory).verdict == "silent"


def test_guest_disabled_unknown_and_no_group_are_refused(directory):
    from mailguard.access import Person
    directory.people[f"old@{D}"] = Person(f"old@{D}", "Old", enabled=False, groups=("sales-team",))
    directory.people[f"new@{D}"] = Person(f"new@{D}", "New")
    assert gate(f"karim.ext@{D}", directory).verdict == "refuse"
    assert gate(f"old@{D}", directory).verdict == "refuse"
    assert gate(f"nobody@{D}", directory).verdict == "refuse"
    assert gate(f"new@{D}", directory).verdict == "refuse"


def test_member_passes_with_held_areas(directory):
    g = gate(f"omar.nabil@{D}", directory)
    assert g.verdict == "pass" and g.held == {"sales.deals"}


def test_directory_down_raises_rather_than_guessing(directory):
    directory.online = False
    with pytest.raises(DirectoryUnavailable):
        gate(f"sara.adel@{D}", directory)


def test_personal_address_needs_dmarc_pass(directory):
    assert resolve_sender("sara.adel.home@mail.example", "spf=pass; dmarc=pass", directory) == f"sara.adel@{D}"
    assert resolve_sender("sara.adel.home@mail.example", "dmarc=fail", directory) == "sara.adel.home@mail.example"
    assert resolve_sender("sara.adel.home@mail.example", "", directory) == "sara.adel.home@mail.example"


def test_second_pass_all_held_answers_with_everything():
    a = second_pass(SALES | {"payments.collections"}, SALES, None)
    assert a.verdict == "answer" and a.open == SALES


def test_second_pass_none_held_refuses():
    assert second_pass(frozenset({"payments.collections"}), SALES, ["sales.deals"]).verdict == "refuse"


def test_second_pass_model_can_only_narrow():
    # The reader says only deals are needed, but the sender holds only deals: answered, deals only.
    a = second_pass(frozenset({"sales.deals"}), SALES, ["sales.deals"])
    assert a.verdict == "answer" and a.open == {"sales.deals"}


def test_second_pass_needed_area_not_held_refuses():
    a = second_pass(frozenset({"sales.deals"}), SALES, ["sales.commissions", "sales.deals"])
    assert a.verdict == "refuse" and a.missing == {"sales.commissions"} and not a.open


def test_second_pass_unsure_or_invented_answer_opens_only_held():
    for needed in (None, [], ["hr.payroll"], ["anything"]):
        a = second_pass(frozenset({"sales.deals"}), SALES, needed)
        assert a.verdict == "answer" and a.open == {"sales.deals"}


def test_second_pass_never_opens_an_area_outside_the_source():
    a = second_pass(SALES | {"hr.payroll"}, SALES, ["hr.payroll"])
    assert "hr.payroll" not in a.open


def test_second_pass_open_areas_come_from_what_is_held_not_from_the_model():
    src = frozenset({"a", "b", "c"})
    a = second_pass(frozenset({"a", "b"}), src, ["a"])
    assert a.verdict == "answer" and a.open == {"a", "b"}
