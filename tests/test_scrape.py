import csv
import datetime as dt
import json
import random

from tracker.config import Config
from tracker.scrape import parse_delay, plan_requests, progress, run_scrape
from tracker.source import Flight
from tracker.storage import BKK, Storage

START = dt.datetime(2026, 12, 6, 13, 20, tzinfo=BKK)


def make_route(key="cnx-fuk", days=10, **extra):
    cfg = Config.model_validate(
        {
            "defaults": {"max_stops": 1},
            "routes": [
                {
                    "key": key,
                    "name": key,
                    "from": "CNX",
                    "to": "FUK",
                    "depart_from": dt.date(2027, 1, 1),
                    "depart_to": dt.date(2027, 1, 1) + dt.timedelta(days=days - 1),
                    **extra,
                }
            ],
        }
    )
    return cfg.routes[0]


def flight(price, stops=0):
    return Flight(
        price=price,
        currency="THB",
        airlines=["X"],
        airline_code="XX",
        stops=stops,
        duration_min=300,
        dep_time="08:00",
        arr_time="15:00",
        arr_day_offset=0,
    )


def run(plan, search, sleeps=None):
    results = []
    sleeps = [] if sleeps is None else sleeps
    summary = run_scrape(
        plan,
        started_at=START,
        on_result=lambda r, res: results.append(res),
        now=lambda: START,
        search=search,
        sleep=sleeps.append,
        rng=random.Random(1),
        delay_s=(4, 9),
        log=lambda m: None,
    )
    return summary, results


def test_plan_covers_all_dates_shuffled():
    r = make_route(days=30)
    plan = plan_requests([r], dt.date(2026, 12, 6), lambda k, d: None, 200, random.Random(1))
    dates = [d for _, d in plan]
    assert sorted(dates) == r.depart_dates(dt.date(2026, 12, 6))
    assert dates != sorted(dates)


def test_plan_cap_prefers_stalest():
    r = make_route(days=10)
    checked = {dt.date(2027, 1, i): f"2026-12-0{i % 5 + 1}T00:00:00+07:00" for i in range(1, 11)}
    checked[dt.date(2027, 1, 7)] = None  # never checked -> first
    plan = plan_requests([r], dt.date(2026, 12, 6), lambda k, d: checked[d], 3, random.Random(1))
    assert len(plan) == 3
    assert {d for _, d in plan} == {dt.date(2027, 1, 7), dt.date(2027, 1, 5), dt.date(2027, 1, 10)}


def test_statuses_and_health():
    r = make_route(days=4)
    plan = [(r, d) for d in r.depart_dates(dt.date(2026, 12, 6))]
    answers = iter([[flight(9000), flight(8000)], [flight(5000, stops=2)], [], [flight(7000)]])
    summary, results = run(plan, lambda *a: next(answers))
    assert [x.status for x in results] == ["ok", "filtered", "empty", "ok"]
    assert results[0].cheapest.price == 8000
    assert summary.health == "ok"


def test_retry_then_error_with_waits():
    r = make_route(days=1)
    calls = []

    def search(*a):
        calls.append(1)
        raise ConnectionError("blocked")

    sleeps = []
    summary, [res] = run([(r, dt.date(2027, 1, 1))], search, sleeps)
    assert len(calls) == 3 and sleeps == [15, 60]
    assert res.status == "error" and "blocked" in res.error
    assert summary.health == "down"


def test_retry_recovers():
    r = make_route(days=1)
    answers = iter([TimeoutError("slow"), [flight(7000)]])

    def search(*a):
        x = next(answers)
        if isinstance(x, Exception):
            raise x
        return x

    _, [res] = run([(r, dt.date(2027, 1, 1))], search)
    assert res.status == "ok"


def test_stops_route_after_five_failures_in_a_row():
    r = make_route(days=8)
    other = make_route(key="bkk-kix", days=2, to="KIX")
    plan = [(r, d) for d in r.depart_dates(dt.date(2026, 12, 6))]
    plan.insert(2, (other, dt.date(2027, 1, 1)))

    def search(origin, dest, date, opts):
        if date == dt.date(2027, 1, 1) and dest == "FUK":
            return [flight(5000)]
        raise ConnectionError("down")

    summary, results = run(plan, search)
    s = summary.routes["cnx-fuk"]
    assert s.stopped and s.ok == 1 and s.error == 5 and s.skipped == 2
    assert summary.routes["bkk-kix"].error == 1


def test_delay_between_requests_only():
    r = make_route(days=3)
    plan = [(r, d) for d in r.depart_dates(dt.date(2026, 12, 6))]
    sleeps = []
    run(plan, lambda *a: [flight(5000)], sleeps)
    assert len(sleeps) == 2 and all(4 <= s <= 9 for s in sleeps)


def test_parse_delay():
    assert parse_delay("4-9") == (4, 9)
    assert parse_delay("2") == (2, 2)
    assert parse_delay(None) == (4, 9)


def test_storage_writes_spec_format(tmp_path):
    r = make_route(days=2)
    plan = [(r, d) for d in r.depart_dates(dt.date(2026, 12, 6))]
    answers = iter(
        [[flight(8000)], ConnectionError("x"), ConnectionError("x"), ConnectionError("x")]
    )

    def search(*a):
        x = next(answers)
        if isinstance(x, Exception):
            raise x
        return x

    _, results = run(plan, search)
    st = Storage(tmp_path)
    for res in results:
        st.append_history(r.key, START, res, "THB")
        st.update_latest(r.key, START, res, 10, "https://example")

    with (tmp_path / "history" / "cnx-fuk" / "2026-12.csv").open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert rows[0]["observed_at"] == "2026-12-06T13:20:00+07:00"
    assert rows[0]["min_price"] == "8000" and rows[0]["status"] == "ok"
    assert rows[1]["min_price"] == "" and rows[1]["status"] == "error"

    latest = json.loads((tmp_path / "latest" / "cnx-fuk.json").read_text("utf-8"))
    assert list(latest["dates"]) == ["2027-01-01"]  # error date not written
    assert latest["dates"]["2027-01-01"]["flights"][0]["price"] == 8000
    assert (
        Storage(tmp_path).last_checked("cnx-fuk", dt.date(2027, 1, 1))
        == "2026-12-06T13:20:00+07:00"
    )


def test_mismatch_with_google_lowest_is_flagged():
    from tracker.source import PriceInsight, SearchResult

    r = make_route(days=2)
    plan = [(r, d) for d in r.depart_dates(dt.date(2026, 12, 6))]

    def search(*a):
        res = SearchResult([flight(8188), flight(9000)])
        res.insight = PriceInsight("typical", 5300, 10500, google_lowest=6530)
        return res

    logs = []
    summary = run_scrape(
        plan,
        started_at=START,
        on_result=lambda *a: None,
        now=lambda: START,
        search=search,
        sleep=lambda s: None,
        rng=random.Random(1),
        log=logs.append,
    )
    assert summary.to_dict()["mismatch"] == 2
    assert any("Google says cheapest is 6,530 but we parsed 8,188" in m for m in logs)


def test_price_level_written_to_history(tmp_path):
    from tracker.source import PriceInsight, SearchResult

    r = make_route(days=1)

    def search(*a):
        res = SearchResult([flight(6530)])
        res.insight = PriceInsight("typical", 5300, 10500, google_lowest=6530)
        return res

    _, [res] = run([(r, dt.date(2027, 1, 1))], search)
    assert not res.mismatch
    st = Storage(tmp_path)
    st.append_history(r.key, START, res, "THB")
    st.update_latest(r.key, START, res, 10, "u")
    with (tmp_path / "history" / "cnx-fuk" / "2026-12.csv").open(encoding="utf-8") as fh:
        assert next(csv.DictReader(fh))["price_level"] == "typical"
    latest = json.loads((tmp_path / "latest" / "cnx-fuk.json").read_text("utf-8"))
    assert latest["dates"]["2027-01-01"]["insight"]["typical_low"] == 5300


def test_recently_empty_dates_wait_a_day(tmp_path):
    from tracker.scrape import DateResult

    r = make_route(days=3)
    st = Storage(tmp_path)
    empty = DateResult(r.key, dt.date(2027, 1, 2), "empty")
    st.update_latest(r.key, START, empty, 10, "u")
    st.update_latest(
        r.key, START, DateResult(r.key, dt.date(2027, 1, 3), "ok", [flight(1)]), 10, "u"
    )

    def plan_at(now):
        return sorted(
            d
            for _, d in plan_requests(
                [r],
                dt.date(2026, 12, 6),
                st.last_checked,
                200,
                random.Random(1),
                recently_empty=lambda k, d: st.recently_empty(k, d, now),
            )
        )

    assert plan_at(START + dt.timedelta(hours=8)) == [dt.date(2027, 1, 1), dt.date(2027, 1, 3)]
    assert dt.date(2027, 1, 2) in plan_at(START + dt.timedelta(hours=25))


def _with_tab(prices, tab):
    from tracker.source import PriceInsight, SearchResult

    def search(*a):
        res = SearchResult([flight(p) for p in prices])
        res.insight = PriceInsight("typical", 5300, 10500, google_lowest=prices[0])
        res.insight.cheapest_tab = tab
        return res

    return search


def test_cheapest_tab_lower_than_list_becomes_min_price(tmp_path):
    from tracker.storage import entry_price

    r = make_route(days=1)
    _, [res] = run([(r, dt.date(2027, 1, 1))], _with_tab([6530, 9791], 5896))
    assert res.tab_price == 5896 and res.min_price == 5896
    assert res.cheapest.price == 6530  # flight details stay as listed
    st = Storage(tmp_path)
    st.append_history(r.key, START, res, "THB")
    st.update_latest(r.key, START, res, 10, "u")
    with (tmp_path / "history" / "cnx-fuk" / "2026-12.csv").open(encoding="utf-8") as fh:
        assert next(csv.DictReader(fh))["min_price"] == "5896"
    latest = json.loads((tmp_path / "latest" / "cnx-fuk.json").read_text("utf-8"))
    assert entry_price(latest["dates"]["2027-01-01"]) == 5896


def test_cheapest_tab_equal_or_higher_is_ignored():
    r = make_route(days=1)
    for tab in (6530, 7000, None):
        _, [res] = run([(r, dt.date(2027, 1, 1))], _with_tab([6530], tab))
        assert res.tab_price is None and res.min_price == 6530


def test_cheapest_tab_ignored_when_filters_removed_cheaper_flights():
    # the cheapest listed flight has 2 stops and is filtered out: the tab's fare
    # may be that flight, so it is not trusted
    from tracker.source import PriceInsight, SearchResult

    r = make_route(days=1)

    def search(*a):
        res = SearchResult([flight(5000, stops=2), flight(7000)])
        res.insight = PriceInsight(None, None, None, None, cheapest_tab=4800)
        return res

    _, [res] = run([(r, dt.date(2027, 1, 1))], search)
    assert res.cheapest.price == 7000 and res.tab_price is None and res.min_price == 7000


def test_entry_price_without_tab():
    from tracker.storage import entry_price

    assert entry_price({"flights": [{"price": 6530}]}) == 6530
    assert entry_price({"flights": [{"price": 6530}], "tab_price": None}) == 6530
    assert entry_price({"flights": []}) is None


def test_history_keeps_search_and_top_flights(tmp_path):
    r = make_route(days=1)
    res = run([(r, dt.date(2027, 1, 1))], lambda *a: [flight(p) for p in (7000, 6000, 9000)])[1][0]
    st = Storage(tmp_path)
    st.append_history(r.key, START, res, "THB", r.search_key, top_n=2)
    [row] = st.read_history(r.key, search=r.search_key)
    assert row["min_price"] == "6000" and row["search"] == r.search_key and row["quality"] == ""
    flights = st.read_flights(r.key)
    assert [(f["rank"], f["price"]) for f in flights] == [("1", "6000"), ("2", "7000")]
    assert st.read_history(r.key, search="other") == []


def test_old_history_file_is_upgraded_not_dropped(tmp_path):
    r = make_route(days=1)
    st = Storage(tmp_path)
    path = st.history_path(r.key, START)
    path.parent.mkdir(parents=True)
    old_header = "observed_at,depart_date,min_price,currency,airline,stops,duration_min,dep_time,arr_time,n_results,price_level,status"  # noqa: E501
    path.write_text(
        old_header + "\n2026-12-05T06:40:00+07:00,2027-01-01,8188,THB,X,1,,,,3,,ok\n", "utf-8"
    )
    res = run([(r, dt.date(2027, 1, 1))], lambda *a: [flight(6000)])[1][0]
    st.append_history(r.key, START, res, "THB", r.search_key)
    rows = st.read_history(r.key)
    assert [x["min_price"] for x in rows] == ["8188", "6000"]
    assert rows[0]["search"] == "" and rows[1]["search"] == r.search_key
    assert path.read_text("utf-8").splitlines()[0].endswith(",tab_price,search,quality")


def test_progress_shows_count_percent_and_eta():
    assert progress(30, 150, START, START + dt.timedelta(minutes=5)) == "[ 30/150  20% eta 20m00s]"
    assert progress(150, 150, START, START + dt.timedelta(minutes=25)) == "[150/150 100% eta done]"
