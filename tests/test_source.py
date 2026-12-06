import datetime as dt
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from fast_flights import FlightsNotFound
from fast_flights.parser import parse_js

from tracker import source
from tracker.source import Flight, SearchOptions, filter_flights, search_one_way

FIXTURES = Path(__file__).parent / "fixtures"
FIXTURE = FIXTURES / "cnx-fuk-2027-03-12.ds1.js"
UNPRICED = FIXTURES / "cnx-fuk-2027-02-14-unpriced.ds1.js"
TOP_FLIGHTS = FIXTURES / "cnx-fuk-2027-01-07-top-flights.ds1.js"
DATE = dt.date(2027, 3, 12)


def seg(frm, to, dep_d, dep_t, arr_d, arr_t, dur):
    return NS(
        from_airport=NS(code=frm, name=frm),
        to_airport=NS(code=to, name=to),
        departure=NS(date=dep_d, time=dep_t),
        arrival=NS(date=arr_d, time=arr_t),
        duration=dur,
        plane_type="A320",
    )


def page(js: str) -> str:
    return f'<html><script class="ds:1">{js}</script></html>'


def fake_google(monkeypatch, html: str = "", raw=None):
    """Replace the network call; optionally replace parsing with a fixed result."""
    monkeypatch.setattr(source, "fetch_flights_html", lambda q: html)
    if raw is not None:
        monkeypatch.setattr(source, "_parse_page", raw)


def test_real_google_payload_converts(monkeypatch):
    fake_google(monkeypatch, page(FIXTURE.read_text("utf-8")))
    flights = search_one_way("CNX", "FUK", DATE, SearchOptions())
    assert flights, "fixture should contain flights"
    assert [f.price for f in flights] == sorted(f.price for f in flights)
    f = flights[0]
    assert f.currency == "THB"
    assert f.segments[0].from_airport == "CNX"
    assert f.segments[-1].to_airport == "FUK"
    assert f.stops == len(f.segments) - 1
    assert f.dep_time and f.arr_time and f.duration_min


def test_unpriced_itinerary_does_not_break_the_page(monkeypatch):
    # fast-flights 3.1 raises IndexError on this real page; we drop the unpriced item
    js = UNPRICED.read_text("utf-8")
    with pytest.raises(IndexError):
        parse_js(js)
    fake_google(monkeypatch, page(js))
    flights = search_one_way("CNX", "FUK", dt.date(2027, 2, 14), SearchOptions())
    assert len(flights) == 11  # 3 top + 8 priced others
    assert flights[0].price == 11830


def test_top_flights_are_included(monkeypatch):
    # fast-flights 3.1 reads only "Other flights"; Google put the cheapest
    # fare (Thai AirAsia 6,530) in "Top flights" on this real page.
    js = TOP_FLIGHTS.read_text("utf-8")
    assert min(f.price for f in parse_js(js)) == 8188
    fake_google(monkeypatch, page(js))
    flights = search_one_way("CNX", "FUK", dt.date(2027, 1, 7), SearchOptions())
    assert (flights[0].price, flights[0].airlines) == (6530, ["Thai AirAsia"])
    assert flights[0].layovers == ["DMK"]
    assert len(flights) == 12


def test_duplicate_itinerary_in_both_lists_counted_once():
    import json

    js = TOP_FLIGHTS.read_text("utf-8")
    head, rest = js.split("data:", 1)
    data, tail = rest.rsplit(",", 1)
    payload = json.loads(data)
    payload[3][0].append(payload[2][0][0])  # same AirAsia itinerary in both lists
    dup = head + "data:" + json.dumps(payload) + "," + tail
    assert len(source.parse_flight_script(dup)) == 12


def test_layover_counts_in_total_duration(monkeypatch):
    raw = NS(
        type="UO",
        price=8188,
        airlines=["Hong Kong Express"],
        flights=[
            seg("CNX", "HKG", (2027, 3, 12), (19, 40), (2027, 3, 12), (23, 25), 165),
            seg("HKG", "FUK", (2027, 3, 13), (12, 55), (2027, 3, 13), (17, 0), 185),
        ],
    )
    fake_google(monkeypatch, raw=lambda html: [raw])
    [f] = search_one_way("CNX", "FUK", DATE, SearchOptions())
    # 165 + 185 flying + 13h30 layover in HKG
    assert f.duration_min == 165 + 185 + 810
    assert f.stops == 1
    assert f.layovers == ["HKG"]
    assert (f.dep_time, f.arr_time, f.arr_day_offset) == ("19:40", "17:00", 1)
    assert f.airline_code == "UO"


def test_missing_fields_become_none(monkeypatch):
    raw = NS(type="multi", price=9000, airlines=None, flights=[NS(duration=None)])
    fake_google(monkeypatch, raw=lambda html: [raw, NS(price=None)])
    [f] = search_one_way("CNX", "FUK", DATE, SearchOptions())
    assert f.price == 9000
    assert f.airlines == [] and f.airline_code is None
    assert f.duration_min is None and f.dep_time is None and f.arr_day_offset is None


def test_no_flights_is_empty_not_error(monkeypatch):
    def none_found(html):
        raise FlightsNotFound("none")

    fake_google(monkeypatch, raw=none_found)
    assert search_one_way("CNX", "FUK", DATE, SearchOptions()) == []


@pytest.mark.parametrize(
    "html, kind",
    [
        ("<html><body>Before you continue to Google</body></html>", "consent page"),
        (
            "<html><head><title>Verifying...</title></head><body>Verifying your request..."
            "<script>location.replace('https://www.google.com/sgsync?url=x')</script></body></html>",
            r"verify page \(sgsync\)",
        ),
        (
            "<html><body>Our systems have detected unusual traffic</body></html>",
            "BLOCKED",
        ),
        ("<html><body>something else</body></html>", "unknown page"),
    ],
)
def test_page_without_flight_data_raises(monkeypatch, html, kind):
    fake_google(monkeypatch, html)
    with pytest.raises(source.PageError, match=kind):
        search_one_way("CNX", "FUK", DATE, SearchOptions())


def test_query_uses_one_way_and_currency():
    url = source.google_flights_url("CNX", "FUK", DATE, SearchOptions(currency="THB"))
    assert url.startswith("https://www.google.com/travel/flights")
    assert "curr=THB" in url


def flight(price, stops=0, duration=300, airlines=("Thai AirAsia",), code="FD"):
    return Flight(
        price=price,
        currency="THB",
        airlines=list(airlines),
        airline_code=code,
        stops=stops,
        duration_min=duration,
        dep_time="08:00",
        arr_time="15:00",
        arr_day_offset=0,
    )


def test_filters():
    flights = [
        flight(5000, stops=2),
        flight(6000, duration=20 * 60),
        flight(7000, airlines=("Thai Vietjet Air",), code="VZ"),
        flight(8000),
        flight(4000, duration=None),
    ]
    kept = filter_flights(flights, max_stops=1, max_duration_h=16, exclude_airlines=["vz"])
    assert [f.price for f in kept] == [4000, 8000]
    kept = filter_flights(flights, max_stops=None, max_duration_h=None, exclude_airlines=[])
    assert [f.price for f in kept] == [4000, 5000, 6000, 7000, 8000]


@pytest.mark.parametrize(
    "fixture, expected",
    [
        ("cnx-fuk-2027-01-07-top-flights.ds1.js", ("typical", 5300, 10500, 6530, 2)),
        ("cnx-fuk-2027-02-14-unpriced.ds1.js", ("high", 5400, 11500, 11830, 5)),
        ("cnx-fuk-2027-03-12.ds1.js", ("typical", 6300, 14000, 8188, 2)),
    ],
)
def test_price_insight_from_real_pages(monkeypatch, fixture, expected):
    fake_google(monkeypatch, page((FIXTURES / fixture).read_text("utf-8")))
    result = search_one_way("CNX", "FUK", DATE, SearchOptions())
    i = result.insight
    assert (i.level, i.typical_low, i.typical_high, i.google_lowest, i.level_code) == expected
    # Google's cheapest equals ours on every real page we keep
    assert result[0].price == i.google_lowest


def test_price_insight_missing_is_none():
    assert source._price_insight([None] * 5) is None
    assert source._price_insight([0, 1, 2, 3, 4, []]) is None


def test_query_with_several_airports_encodes_all_of_them():
    import base64

    from fast_flights.pb.flights_pb2 import Info

    single = source._query("BKK", "FUK", DATE, SearchOptions())
    multi = source._query("BKK/DMK", "FUK", DATE, SearchOptions())
    raw = base64.b64decode(multi.to_str())
    assert b"BKK" in raw and b"DMK" in raw and b"FUK" in raw
    # same search otherwise: identical bytes once the extra airport is ignored
    parsed = Info()
    parsed.ParseFromString(base64.b64decode(single.to_str()))
    assert parsed.data[0].from_airport.airport == "BKK"
    assert "tfs=" in source.google_flights_url("BKK/DMK", "FUK", DATE, SearchOptions())


def test_cheapest_tab_price_from_real_page(monkeypatch):
    # 30 Jan 2027: Google's list starts at AirAsia ฿6,530 while its Cheapest
    # tab says "from ฿5,896" (what the browser showed after loading).
    page_js = (FIXTURES / "cnx-fuk-2027-01-30-cheapest-tab.ds1.js").read_text("utf-8")
    fake_google(monkeypatch, page(page_js))
    result = search_one_way("CNX", "FUK", DATE, SearchOptions())
    assert result[0].price == 6530
    assert result.insight.cheapest_tab == 5896


@pytest.mark.parametrize(
    "fixture, listed, tab",
    [
        ("cnx-fuk-2027-01-07-top-flights.ds1.js", 6530, 5852),  # the "from ฿5,852" seen on 7 Jan
        ("cnx-fuk-2027-02-14-unpriced.ds1.js", 11830, 11830),
        ("cnx-fuk-2027-03-12.ds1.js", 8188, 8188),
    ],
)
def test_cheapest_tab_on_other_pages(monkeypatch, fixture, listed, tab):
    fake_google(monkeypatch, page((FIXTURES / fixture).read_text("utf-8")))
    result = search_one_way("CNX", "FUK", DATE, SearchOptions())
    assert (result[0].price, result.insight.cheapest_tab) == (listed, tab)


def test_cheapest_tab_missing_is_none():
    assert source._cheapest_tab([None] * 5) is None
    assert source._cheapest_tab([None] * 30 + [[[None, None], "t"]]) is None


ERROR_PAGE = (
    "AF_initDataCallback({key: 'ds:1',  data:[%d,null,[[\"type.googleapis.com/travel.frontend"
    '.flights.ErrorResponse",[[null,[[1,2,3],null,null,null,null,[[0]]],0,"a","b"],0]]]],'
    "errorHasStatus: true,});"
)


def test_error_3_means_no_flights(monkeypatch):
    # what Google sends for a date outside the schedule
    fake_google(monkeypatch, page(ERROR_PAGE % 3))
    assert search_one_way("CNX", "FUK", DATE, SearchOptions()) == []


def test_error_13_is_a_failed_search_not_empty(monkeypatch):
    # what GitHub's runners get for every search (6 Dec 2026)
    fake_google(monkeypatch, page(ERROR_PAGE % 13))
    with pytest.raises(source.PageError, match="Google error 13"):
        search_one_way("CNX", "FUK", DATE, SearchOptions())
