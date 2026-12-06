import datetime as dt
import json

from tracker.build import build
from tracker.config import Config
from tracker.scrape import DateResult
from tracker.source import Flight
from tracker.storage import BKK, Storage

CFG = Config.model_validate(
    {
        "routes": [
            {
                "key": "cnx-fuk",
                "name": "Chiang Mai → Fukuoka",
                "from": "CNX",
                "to": "FUK",
                "depart_from": "2027-01-01",
                "depart_to": "2027-01-08",
            },
            {
                "key": "bkk-kix",
                "name": "off, no data",
                "enabled": False,
                "from": "BKK",
                "to": "KIX",
                "depart_from": "2027-06-01",
                "depart_to": "2027-06-02",
            },
        ]
    }
)
ROUTE = CFG.routes[0]


def flight(price):
    return Flight(
        price=price,
        currency="THB",
        airlines=["Hong Kong Express"],
        airline_code="UO",
        stops=1,
        duration_min=1200,
        dep_time="19:40",
        arr_time="17:00",
        arr_day_offset=1,
        layovers=["HKG"],
    )


def seed(tmp_path):
    st = Storage(tmp_path / "data")
    runs = [
        (dt.datetime(2026, 12, 5, 6, 40, tzinfo=BKK), {1: 9000, 2: 12000, 3: None}),
        (dt.datetime(2026, 12, 6, 13, 20, tzinfo=BKK), {1: 8500, 2: 11000, 3: 15000, 4: 10000}),
    ]
    for observed, prices in runs:
        for day, price in prices.items():
            date = dt.date(2027, 1, day)
            if price is None:
                res = DateResult(ROUTE.key, date, "error", error="x")
            else:
                res = DateResult(ROUTE.key, date, "ok", flights=[flight(price)], n_raw=3)
            st.append_history(ROUTE.key, observed, res, "THB", ROUTE.search_key)
            st.update_latest(ROUTE.key, observed, res, 10, "https://g", ROUTE.search_key)
    # a date that already departed must drop out of the calendar
    old = DateResult(ROUTE.key, dt.date(2026, 12, 1), "ok", flights=[flight(100)])
    st.update_latest(ROUTE.key, runs[0][0], old, 10, "https://g", ROUTE.search_key)
    st.save_state({"last_run": {"health": "ok", "started_at": "2026-12-06T13:20:00+07:00"}})
    return st


def read(path):
    return json.loads(path.read_text("utf-8"))


def test_build_outputs(tmp_path):
    st = seed(tmp_path)
    out = tmp_path / "site" / "data"
    now = dt.datetime(2026, 12, 6, 14, 0, tzinfo=BKK)
    build(CFG, st, out, now.date(), now)

    index = read(out / "index.json")
    assert index["last_run"]["health"] == "ok"
    assert [r["key"] for r in index["routes"]] == ["cnx-fuk"]  # disabled w/o data skipped
    r = index["routes"][0]
    assert r["current_min"]["price"] == 8500 and r["current_min"]["date"] == "2027-01-01"
    # all-time low comes from history rows (the 100 THB snapshot-only entry is not history)
    assert r["all_time_low"]["price"] == 8500
    assert r["n_dates"] == 4 and r["n_priced"] == 4
    assert [p["day"] for p in r["sparkline"]] == ["2026-12-05", "2026-12-06"]

    cal = read(out / "cnx-fuk" / "calendar.json")
    assert [d["date"] for d in cal["dates"]] == [
        "2027-01-01",
        "2027-01-02",
        "2027-01-03",
        "2027-01-04",
    ]
    tiers = {d["date"]: d["tier"] for d in cal["dates"]}
    assert tiers["2027-01-01"] == "cheap" and tiers["2027-01-03"] == "expensive"

    trend = read(out / "cnx-fuk" / "trend.json")
    assert [(d["day"], d["price"]) for d in trend["days"]] == [
        ("2026-12-05", 9000),
        ("2026-12-06", 8500),
    ]

    day3 = read(out / "cnx-fuk" / "dates" / "2027-01-03.json")
    assert [h["status"] for h in day3["history"]] == ["error", "ok"]
    assert day3["latest"]["flights"][0]["price"] == 15000
    assert day3["latest"]["booking_url"] == "https://g"


def test_build_with_no_data(tmp_path):
    out = tmp_path / "out"
    now = dt.datetime(2026, 12, 6, 14, 0, tzinfo=BKK)
    build(CFG, Storage(tmp_path / "data"), out, now.date(), now)
    index = read(out / "index.json")
    assert index["last_run"] is None
    assert index["routes"][0]["current_min"] is None
    assert read(out / "cnx-fuk" / "calendar.json")["dates"] == []


def test_other_searches_and_invalid_rows_are_kept_but_not_compared(tmp_path):
    st = seed(tmp_path)
    observed = dt.datetime(2026, 12, 6, 21, 10, tzinfo=BKK)
    cheap = DateResult(ROUTE.key, dt.date(2027, 1, 1), "ok", flights=[flight(3000)], n_raw=1)
    # same route key, but searched with other settings (e.g. before a config change)
    st.append_history(ROUTE.key, observed, cheap, "THB", "CNX>FUK|stops:0|economy|adults:1|THB")
    # a row known to be wrong
    st.append_history(ROUTE.key, observed, cheap, "THB", ROUTE.search_key)
    path = st.history_path(ROUTE.key, observed)
    rows = path.read_text("utf-8").splitlines()
    rows[-1] = rows[-1] + "invalid:test"  # quality is the last column, empty until now
    path.write_text("\n".join(rows) + "\n", "utf-8")

    assert len(st.read_history(ROUTE.key, include_invalid=True)) == 9
    out = tmp_path / "site" / "data"
    build(CFG, st, out, dt.date(2026, 12, 6), observed)
    r = read(out / "index.json")["routes"][0]
    assert r["all_time_low"]["price"] == 8500  # neither 3,000 row counts
