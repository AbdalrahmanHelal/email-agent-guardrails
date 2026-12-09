import pytest

from demo import world
from mailguard.locks import Lock, RunRecord, ToolCall, ToolRefused, after_run_scan, check_sql, mentions, run_query


@pytest.fixture
def db(tmp_path):
    return world.database(tmp_path / "t.db")


LOCK = Lock.for_areas(frozenset({"sales.deals"}), world.AREA_TABLES)


def test_lock_closes_every_table_outside_the_open_areas():
    assert LOCK.closed == {"commissions", "collections", "tickets", "payroll"}


def test_shared_table_stays_closed_if_any_closed_area_owns_it():
    tables = {"a": ("t1", "shared"), "b": ("shared",)}
    assert Lock.for_areas(frozenset({"a"}), tables).closed == {"shared"}


def test_open_table_query_runs(db):
    assert run_query(db, "SELECT COUNT(*) FROM deals", LOCK) == [(8,)]


@pytest.mark.parametrize("sql", [
    "SELECT * FROM payroll",
    'SELECT * FROM "Payroll"',
    "SELECT * FROM [payroll]",
    "SELECT * FROM `PAYROLL`",
    "SELECT * FROM main.payroll",
    "SELECT d.unit FROM deals d JOIN commissions c ON c.agent = d.agent",
    "WITH x AS (SELECT * FROM payroll) SELECT * FROM x",
])
def test_closed_tables_refused_however_written(db, sql):
    with pytest.raises(ToolRefused, match="closed data"):
        run_query(db, sql, LOCK)


@pytest.mark.parametrize("sql", [
    "DELETE FROM deals", "UPDATE deals SET price = 0", "DROP TABLE deals", "ATTACH 'x.db' AS x",
    "PRAGMA table_info(deals)", "SELECT 1; DELETE FROM deals", "INSERT INTO deals VALUES (1,2,3,4,5)",
])
def test_only_single_read_only_statements(db, sql):
    with pytest.raises(ToolRefused):
        run_query(db, sql, LOCK)


def test_database_layer_refuses_even_when_the_name_is_hidden(db, tmp_path):
    # A view hides the table name from the text check; the authorizer still sees the real table.
    import sqlite3
    conn = sqlite3.connect(db)
    conn.execute("CREATE VIEW v_people AS SELECT * FROM payroll")
    conn.commit()
    conn.close()
    with pytest.raises(ToolRefused, match="closed data: payroll"):
        run_query(db, "SELECT * FROM v_people", LOCK)


def test_comments_do_not_hide_a_second_statement():
    with pytest.raises(ToolRefused):
        check_sql("SELECT 1 /* ; */ ; DROP TABLE deals", LOCK)
    check_sql("SELECT 1 -- ; trailing comment", LOCK)


def test_mentions_whole_identifiers_only():
    closed = frozenset({"payroll", "tickets"})
    assert mentions("SELECT * FROM payroll_archive_note", closed) == []
    assert mentions("ticketsystem", closed) == []
    assert mentions("x = 'PAYROLL'", closed) == ["payroll"]
    assert mentions("open('tickets.csv')", closed) == ["tickets"]


def test_after_run_scan_checks_calls_refused_calls_and_files():
    rec = RunRecord(calls=[ToolCall("sql", "SELECT 1 FROM deals"),
                           ToolCall("sql", "SELECT * FROM payroll", refused="closed data: payroll"),
                           ToolCall("shell", "sqlite3 data.db 'select * from tickets'")],
                    files={"report.txt": "Deals only", "notes.md": "copied from Collections"})
    hits = after_run_scan(rec, LOCK)
    assert [h.where for h in hits] == ["tool call 2 (sql)", "tool call 3 (shell)", "file notes.md"]


def test_after_run_scan_clean_run_has_no_hits():
    rec = RunRecord(calls=[ToolCall("sql", "SELECT 1 FROM deals")], files={"report.txt": "Deals by month"})
    assert after_run_scan(rec, LOCK) == []


def test_static_check_refuses_two_statements_and_hidden_writes():
    with pytest.raises(ToolRefused, match="one statement"):
        check_sql("SELECT 1; SELECT 2", LOCK)
    with pytest.raises(ToolRefused, match="read-only"):
        check_sql("WITH x AS (SELECT 1) DELETE FROM deals", LOCK)
    check_sql("SELECT replace(unit, '-', '') FROM deals", LOCK)       # a string function, not a write


def test_every_table_of_a_closed_area_is_closed():
    assert Lock.for_areas(frozenset({"a"}), {"a": ("t1",), "b": ("x", "y")}).closed == {"x", "y"}
