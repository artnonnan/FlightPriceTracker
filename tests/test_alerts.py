import datetime as dt

import httpx
import pytest

from tracker import telegram
from tracker.alerts import evaluate, th_date
from tracker.config import Config
from tracker.storage import BKK

NOW = dt.datetime(2026, 12, 6, 13, 30, tzinfo=BKK)
URL = "https://me.github.io/FlightPriceTracker/"


def config(**alert):
    return Config.model_validate(
        {
            "routes": [
                {
                    "key": "cnx-fuk",
                    "name": "Chiang Mai → Fukuoka",
                    "from": "CNX",
                    "to": "FUK",
                    "depart_from": "2027-01-01",
                    "depart_to": "2027-05-31",
                    "alert": alert,
                }
            ]
        }
    )


def latest(prices: dict[str, int | None]):
    dates = {}
    for date, price in prices.items():
        flights = [] if price is None else [
            {"price": price, "airlines": ["Hong Kong Express"], "stops": 1}
        ]  # fmt: skip
        dates[date] = {"flights": flights, "booking_url": f"https://g/{date}"}
    return {"cnx-fuk": {"dates": dates}}


def run(cfg, prices, state, now=NOW, **kw):
    return evaluate(cfg, latest(prices), state, now=now, dashboard_url=URL, **kw)


def test_th_date():
    assert th_date("2027-03-12") == "ศ. 12 มี.ค. 27"


def test_first_run_reports_cheapest_and_count_of_ties():
    cfg = config()
    r = run(cfg, {"2027-01-07": 8188, "2027-02-25": 8188, "2027-03-01": 9000}, {})
    [msg] = r.messages
    assert "ราคาต่ำสุดที่เจอตอนนี้ ฿8,188" in msg
    assert "พฤ. 7 ม.ค. 27" in msg  # earliest of the tied dates
    assert "และอีก 1 วันที่ราคาเท่ากัน" in msg
    assert f'href="{URL}#/cnx-fuk/2027-01-07"' in msg
    assert 'href="https://g/2027-01-07"' in msg
    assert r.state["routes"]["cnx-fuk"]["low"]["price"] == 8188


def test_new_low_only_when_lower_and_counts_dates_below_old_low():
    cfg = config()
    state = run(cfg, {"2027-01-07": 8188}, {}).state
    assert run(cfg, {"2027-01-07": 8188, "2027-01-08": 9000}, state).messages == []
    r = run(cfg, {"2027-01-07": 8100, "2027-01-08": 8000, "2027-01-09": 8150}, state)
    [msg] = r.messages
    assert "ต่ำสุดใหม่ ฿8,000 (เดิม ฿8,188)" in msg
    assert "และอีก 2 วันที่ต่ำกว่าเดิม" in msg
    assert r.state["routes"]["cnx-fuk"]["low"]["price"] == 8000
    # same prices again: no repeat
    assert run(cfg, {"2027-01-08": 8000}, r.state).messages == []


def test_min_drop_pct():
    cfg = config(min_drop_pct=5)
    state = run(cfg, {"2027-01-07": 10000}, {}).state
    assert run(cfg, {"2027-01-07": 9600}, state).messages == []
    assert run(cfg, {"2027-01-07": 9500}, state).messages


def test_departed_low_resets_baseline_quietly():
    cfg = config()
    state = run(cfg, {"2027-01-07": 8000}, {}).state
    later = dt.datetime(2027, 1, 8, 6, 40, tzinfo=BKK)
    r = run(cfg, {"2027-01-07": 8000, "2027-01-09": 9500}, state, now=later)
    assert r.messages == []
    assert r.state["routes"]["cnx-fuk"]["low"]["depart_date"] == "2027-01-09"


def test_target_price_one_line_plus_count_and_dedupe():
    cfg = config(target_price=9000, notify_new_low=False)
    prices = {"2027-01-07": 8500, "2027-01-08": 8800, "2027-01-09": 9000, "2027-01-10": 9900}
    r = run(cfg, prices, {})
    [msg] = r.messages
    assert "ต่ำกว่าเป้า ฿9,000: ฿8,500" in msg
    assert "และอีก 2 วันที่ต่ำกว่าเป้า" in msg
    # unchanged prices: nothing; one date drops further: alert for that date only
    assert run(cfg, prices, r.state).messages == []
    r2 = run(cfg, {**prices, "2027-01-09": 8900}, r.state)
    [msg2] = r2.messages
    assert "฿8,900" in msg2 and "และอีก" not in msg2


def test_scraper_down_once_per_day():
    cfg = config(notify_new_low=False)
    state = {"last_run": {"health": "down", "succeeded": 12, "planned": 151}}
    r = run(cfg, {}, state, run_url="https://run/1")
    [msg] = r.messages
    assert "12/151" in msg and 'href="https://run/1"' in msg
    assert run(cfg, {}, r.state).messages == []
    tomorrow = NOW + dt.timedelta(days=1)
    assert run(cfg, {}, r.state, now=tomorrow).messages


def test_workflow_failure_reported():
    cfg = config(notify_new_low=False)
    r = run(cfg, {}, {"last_run": {"health": "ok"}}, scrape_failed=True)
    assert "workflow ล้ม" in r.text


def test_input_state_not_mutated():
    cfg = config()
    state = {}
    run(cfg, {"2027-01-07": 8000}, state)
    assert state == {}


def test_telegram_send_and_error_hides_token():
    seen = {}

    def handler(request: httpx.Request):
        seen["url"] = str(request.url)
        seen["body"] = request.content.decode()
        return httpx.Response(200, json={"ok": True})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    telegram.send("<b>hi</b>", "SECRET", "42", client=client)
    assert seen["url"].endswith("/botSECRET/sendMessage")
    assert "parse_mode=HTML" in seen["body"] and "chat_id=42" in seen["body"]

    bad = httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(400, json={"ok": False}))
    )
    with pytest.raises(telegram.TelegramError) as e:
        telegram.send("x", "SECRET", "42", client=bad)
    assert "SECRET" not in str(e.value)


def test_changed_search_starts_a_new_baseline():
    cfg = config()
    state = run(cfg, {"2027-01-07": 6000}, {}).state
    assert state["routes"]["cnx-fuk"]["low"]["search"] == cfg.routes[0].search_key
    # the route now searches other airports/filters: its old low says nothing
    state["routes"]["cnx-fuk"]["low"]["search"] = "CNX>FUK|stops:1|economy|adults:1|THB"
    [msg] = run(cfg, {"2027-01-07": 9000}, state).messages
    assert "ราคาต่ำสุดที่เจอตอนนี้ ฿9,000" in msg


def test_latest_entries_from_another_search_are_ignored():
    cfg = config()
    data = latest({"2027-01-07": 5000, "2027-01-08": 9000})
    data["cnx-fuk"]["dates"]["2027-01-07"]["search"] = "CNX>FUK|stops:1|economy|adults:1|THB"
    r = evaluate(cfg, data, {}, now=NOW, dashboard_url=URL)
    assert "฿9,000" in r.messages[0] and "฿5,000" not in r.messages[0]
