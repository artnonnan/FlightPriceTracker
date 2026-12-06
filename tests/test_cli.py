import datetime as dt
import json

from tracker import __main__ as cli
from tracker.scrape import RouteSummary, RunSummary, merge_reports
from tracker.storage import BKK


def report(key, started, ok=0, empty=0, error=0, rows=0):
    s = RunSummary(
        started_at=started,
        finished_at=started + dt.timedelta(minutes=20),
        routes={key: RouteSummary(planned=ok + empty + error, ok=ok, empty=empty, error=error)},
    )
    d = s.to_dict()
    d["rows"] = rows
    return d


T0 = dt.datetime(2026, 12, 6, 21, 10, tzinfo=BKK)


def test_merge_reports_sums_routes_and_recomputes_health():
    merged = merge_reports(
        [
            report("cnx-fuk", T0, ok=151, rows=151),
            report("bkk-fuk-q4", T0 + dt.timedelta(seconds=30), ok=40, empty=52, rows=92),
        ]
    )
    assert merged["planned"] == 243 and merged["ok"] == 191 and merged["rows"] == 243
    assert merged["health"] == "ok"
    assert merged["started_at"] == T0.isoformat(timespec="seconds")
    assert sorted(merged["routes"]) == ["bkk-fuk-q4", "cnx-fuk"]
    assert merge_reports([]) is None


def test_merge_reports_down_when_no_route_has_prices():
    merged = merge_reports([report("a", T0, empty=10), report("b", T0, empty=5)])
    assert merged["health"] == "down"


def test_routes_command_lists_enabled(capsys):
    assert cli.main(["routes"]) == 0
    keys = json.loads(capsys.readouterr().out)
    assert "bkk-kix" in keys and "cnx-fuk" not in keys  # cnx-fuk is disabled
    assert cli.main(["routes", "--route", "cnx-fuk"]) == 0
    assert json.loads(capsys.readouterr().out) == ["cnx-fuk"]


def test_finalize_writes_last_run(tmp_path, capsys):
    summaries = tmp_path / "summaries"
    summaries.mkdir()
    (summaries / "summary-cnx-fuk.json").write_text(json.dumps(report("cnx-fuk", T0, ok=3)))
    (summaries / "summary-bkk-kix.json").write_text(json.dumps(report("bkk-kix", T0, ok=2)))
    data = tmp_path / "data"
    assert cli.main(["--data", str(data), "finalize", "--summaries", str(summaries)]) == 0
    state = json.loads((data / "state.json").read_text("utf-8"))
    assert state["last_run"]["ok"] == 5 and state["last_run"]["health"] == "ok"


def test_route_with_no_flights_yet_does_not_fail_the_job(tmp_path, monkeypatch):
    # every date "empty" (schedule not open): not a scraper failure for that job
    from tracker import scrape
    from tracker.source import SearchResult

    monkeypatch.setattr(scrape, "search_one_way", lambda *a: SearchResult())
    monkeypatch.setattr(
        cli,
        "run_scrape",
        lambda plan, **kw: scrape.run_scrape(
            plan[:3], **{**kw, "search": lambda *a: SearchResult(), "sleep": lambda s: None}
        ),
    )
    out = tmp_path / "s.json"
    code = cli.main(
        ["--data", str(tmp_path / "d"), "scrape", "--route", "cnx-fuk", "--summary-out", str(out)]
    )
    assert code == 0
    rep = json.loads(out.read_text("utf-8"))
    assert rep["empty"] == 3
    assert not (tmp_path / "d" / "state.json").exists()  # parallel jobs leave state to finalize
