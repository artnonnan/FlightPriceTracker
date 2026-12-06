"""The only module that imports fast-flights.

If the library changes its API, this is the one file to fix.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import re
import urllib.parse
from dataclasses import asdict, dataclass, field
from typing import Any

from fast_flights import (
    FlightQuery,
    FlightsNotFound,
    Passengers,
    create_query,
    fetch_flights_html,
)
from fast_flights.parser import parse_js
from fast_flights.pb.flights_pb2 import Airport
from fast_flights.querying import Query
from selectolax.lexbor import LexborHTMLParser


@dataclass(frozen=True)
class SearchOptions:
    currency: str = "THB"
    language: str = "en"
    adults: int = 1
    seat: str = "economy"
    max_stops: int | None = None


@dataclass
class Segment:
    from_airport: str | None
    to_airport: str | None
    departure: str | None  # local time at from_airport, "YYYY-MM-DDTHH:MM"
    arrival: str | None  # local time at to_airport
    duration_min: int | None
    plane: str | None


@dataclass
class Flight:
    price: int
    currency: str
    airlines: list[str]
    airline_code: str | None  # IATA code, or None for mixed carriers
    stops: int
    duration_min: int | None  # flying time plus layovers
    dep_time: str | None  # "HH:MM" local
    arr_time: str | None  # "HH:MM" local
    arr_day_offset: int | None  # days after the departure date
    layovers: list[str] = field(default_factory=list)
    segments: list[Segment] = field(default_factory=list)
    price_level: str | None = None  # Google's low/typical/high for this search (cheapest only)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _ld(field_number: int, payload: bytes) -> bytes:
    """Protobuf length-delimited field."""

    def varint(n: int) -> bytes:
        out = bytearray()
        while True:
            b, n = n & 0x7F, n >> 7
            out.append(b | (0x80 if n else 0))
            if not n:
                return bytes(out)

    return varint((field_number << 3) | 2) + varint(len(payload)) + payload


@dataclass
class _MultiAirportQuery(Query):
    """A Query with more than one origin/destination airport.

    Google's FlightData allows several airports (fields 13 and 14 repeat), but
    fast-flights declares them as single fields, so the extra airports are
    appended to the serialized bytes by hand.
    """

    extra_from: list[str] = field(default_factory=list)
    extra_to: list[str] = field(default_factory=list)

    def to_bytes(self) -> bytes:
        info = self.pb()
        data = info.data[0].SerializeToString()
        data += b"".join(_ld(13, Airport(airport=a).SerializeToString()) for a in self.extra_from)
        data += b"".join(_ld(14, Airport(airport=a).SerializeToString()) for a in self.extra_to)
        del info.data[:]
        return info.SerializeToString() + _ld(3, data)


def _query(origin: str, dest: str, date: dt.date, opts: SearchOptions) -> Query:
    """`origin`/`dest` are one IATA code or several joined by "/" (e.g. "BKK/DMK")."""
    froms, tos = origin.split("/"), dest.split("/")
    q = create_query(
        flights=[FlightQuery(date=date.isoformat(), from_airport=froms[0], to_airport=tos[0])],
        trip="one-way",
        seat=opts.seat,
        passengers=Passengers(adults=opts.adults),
        language=opts.language,
        currency=opts.currency,
        max_stops=opts.max_stops,
    )
    if len(froms) == 1 and len(tos) == 1:
        return q
    base = {f.name: getattr(q, f.name) for f in dataclasses.fields(Query)}
    return _MultiAirportQuery(**base, extra_from=froms[1:], extra_to=tos[1:])


@dataclass
class PriceInsight:
    """Google's "Prices are currently low/typical/high" box (payload[5])."""

    level: str | None  # low | typical | high, from the typical range
    typical_low: int | None
    typical_high: int | None
    google_lowest: int | None  # the cheapest price Google says this search has
    level_code: int | None = None  # Google's raw code (2 = typical seen; meaning not documented)
    # "Cheapest from ฿X" on the Cheapest tab (payload[30]). Usually equals the
    # cheapest listed flight, but sometimes Google's fuller search found a lower
    # fare that the page's flight list does not show yet.
    cheapest_tab: int | None = None


class SearchResult(list[Flight]):
    """Flights, cheapest first, plus Google's price insight when present."""

    insight: PriceInsight | None = None


def search_one_way(origin: str, dest: str, date: dt.date, opts: SearchOptions) -> SearchResult:
    """Search one departure date. Returns an empty result when Google has no flights.

    Network errors and pages that cannot be parsed (consent wall, block page)
    raise, so the caller can retry.
    """
    html = fetch_flights_html(_query(origin, dest, date, opts))
    try:
        raw = _parse_page(html)
    except FlightsNotFound:
        return SearchResult()
    flights = [f for f in (_convert(r, opts.currency, date) for r in raw) if f is not None]
    result = SearchResult(sorted(flights, key=lambda f: f.price))
    result.insight = getattr(raw, "insight", None)
    return result


def _price_insight(payload: Any) -> PriceInsight | None:
    try:
        box = payload[5]
    except (IndexError, TypeError):
        return None
    if not isinstance(box, list) or len(box) < 6:
        return None

    def price(i: int) -> int | None:
        try:
            v = box[i][1]
            return int(v) if isinstance(v, int | float) else None
        except (IndexError, TypeError):
            return None

    low, high, lowest = price(4), price(5), price(1)
    level = None
    if lowest is not None and low is not None and high is not None:
        level = "low" if lowest < low else "high" if lowest > high else "typical"
    code = box[0] if isinstance(box[0], int) else None
    if low is None and high is None and lowest is None:
        return None
    return PriceInsight(level, low, high, lowest, code)


CHEAPEST_TAB = 30  # [[null, price], token] behind the "Cheapest from ฿X" tab


def _cheapest_tab(payload: Any) -> int | None:
    try:
        v = payload[CHEAPEST_TAB][0][1]
    except (IndexError, TypeError):
        return None
    return int(v) if isinstance(v, int | float) and v > 0 else None


class PageError(Exception):
    """Google returned a page without flight data (blocked, consent wall, layout change)."""


def _page_kind(html: str) -> str:
    """Name the page Google sent instead of results, for the log."""
    low = html[:200_000].lower()
    if "sgsync" in low or "<title>verifying" in low:
        # JS session check for cookie-less visitors; a fresh retry gets results
        return "Google verify page (sgsync)"
    if "unusual traffic" in low or "/sorry/" in low or "captcha" in low:
        return "BLOCKED by Google (captcha / unusual traffic)"
    if "consent.google" in low or "before you continue" in low:
        return "Google consent page"
    return "unknown page"


def _parse_page(html: str) -> list[Any]:
    script = LexborHTMLParser(html).css_first(r"script.ds\:1")
    if script is None:
        raise PageError(f"{_page_kind(html)}: no flight data ({len(html)} bytes)")
    return parse_flight_script(script.text())


TOP_FLIGHTS, OTHER_FLIGHTS = 2, 3  # list positions in Google's ds:1 payload


# ErrorResponse status codes. 3 = no flights for this search (date outside the
# airlines' schedule, no service). Others are failures, not "no flights".
NO_FLIGHTS_CODES = {3}


def _error_code(data: str) -> int | None:
    m = re.match(r"\s*\[(\d+),", data)
    return int(m.group(1)) if m else None


def parse_flight_script(js: str) -> list[Any]:
    """Parse Google's `ds:1` script with fast-flights, fixing two 3.1 bugs.

    1. fast-flights reads only payload[3] ("Other flights") and ignores
       payload[2] ("Top flights"), which often holds the cheapest fare
       (e.g. Thai AirAsia ฿6,530 vs Hong Kong Express ฿8,188 on CNX-FUK).
    2. It fails on the whole page when one itinerary has no price
       (`IndexError` at `k[1][0][1]`).

    We merge both lists into payload[3], drop unpriced and duplicate
    itineraries, then let the library's own parser do the rest.
    """
    try:
        data = js.split("data:", 1)[1].rsplit(",", 1)[0]
    except IndexError as e:
        raise PageError("flight script has no data") from e
    if data.endswith("errorHasStatus: true"):
        code = _error_code(data)
        if code in NO_FLIGHTS_CODES:
            raise FlightsNotFound(f"no flights found (Google error {code})")
        # Not an answer about flights: e.g. 13, which Google returns to GitHub's
        # (Microsoft) runner IPs for every search. Treat as a failed search.
        raise PageError(f"Google error {code} instead of results")
    try:
        payload = json.loads(data)
        merged: list[Any] = []
        seen: set[str] = set()
        for idx in (TOP_FLIGHTS, OTHER_FLIGHTS):
            for item in _flight_list(payload, idx):
                if not _has_price(item):
                    continue
                sig = _signature(item)
                if sig in seen:
                    continue
                seen.add(sig)
                merged.append(item)
        if not isinstance(payload[OTHER_FLIGHTS], list) or not payload[OTHER_FLIGHTS]:
            payload[OTHER_FLIGHTS] = [None]
        insight = _price_insight(payload)
        if (tab := _cheapest_tab(payload)) is not None:
            insight = insight or PriceInsight(None, None, None, None)
            insight.cheapest_tab = tab
        payload[OTHER_FLIGHTS][0] = merged or None
        result = parse_js("data:" + json.dumps(payload) + ", sideChannel: {}")
        result.insight = insight
        return result
    except (IndexError, TypeError, KeyError, ValueError) as e:
        raise PageError(f"cannot parse flight data: {type(e).__name__}: {e}") from e


def _flight_list(payload: Any, idx: int) -> list[Any]:
    try:
        return payload[idx][0] or []
    except (IndexError, TypeError):
        return []


def _signature(item: Any) -> str:
    """Same price and same segments (route, date, time) = same itinerary."""
    try:
        segs = [[s[3], s[6], s[20], s[8]] for s in item[0][2]]
    except (IndexError, TypeError):
        segs = item[0]
    return json.dumps([item[1][0][1], segs])


def _has_price(item: Any) -> bool:
    try:
        return isinstance(item[1][0][1], int | float)
    except (IndexError, TypeError):
        return False


def google_flights_url(origin: str, dest: str, date: dt.date, opts: SearchOptions) -> str:
    try:
        return _query(origin, dest, date, opts).url()
    except Exception:
        frm, to = origin.split("/")[0], dest.split("/")[0]
        q = f"Flights from {frm} to {to} on {date.isoformat()} oneway"
        return "https://www.google.com/travel/flights?q=" + urllib.parse.quote(q)


def _local(simple_dt: Any) -> dt.datetime | None:
    try:
        y, m, d = simple_dt.date
        hh, mm = simple_dt.time
        return dt.datetime(int(y), int(m), int(d), int(hh), int(mm))
    except Exception:
        return None


def _code(airport: Any) -> str | None:
    return getattr(airport, "code", None) or None


def _convert(raw: Any, currency: str, search_date: dt.date) -> Flight | None:
    price = getattr(raw, "price", None)
    if not isinstance(price, int | float) or price <= 0:
        return None

    segments: list[Segment] = []
    times: list[tuple[dt.datetime | None, dt.datetime | None]] = []
    for s in getattr(raw, "flights", None) or []:
        dep = _local(getattr(s, "departure", None))
        arr = _local(getattr(s, "arrival", None))
        times.append((dep, arr))
        duration = getattr(s, "duration", None)
        segments.append(
            Segment(
                from_airport=_code(getattr(s, "from_airport", None)),
                to_airport=_code(getattr(s, "to_airport", None)),
                departure=dep.isoformat(timespec="minutes") if dep else None,
                arrival=arr.isoformat(timespec="minutes") if arr else None,
                duration_min=duration if isinstance(duration, int) else None,
                plane=getattr(s, "plane_type", None) or None,
            )
        )

    first_dep = times[0][0] if times else None
    last_arr = times[-1][1] if times else None

    # Total time: flying time + layovers. A layover is measured between two local
    # times at the same airport, so time zones cancel out.
    total: int | None = None
    if segments and all(s.duration_min is not None for s in segments):
        total = sum(s.duration_min for s in segments)  # type: ignore[misc]
        for (_, prev_arr), (next_dep, _) in zip(times, times[1:], strict=False):
            if prev_arr is None or next_dep is None:
                total = None
                break
            total += max(0, int((next_dep - prev_arr).total_seconds() // 60))

    airline_type = getattr(raw, "type", None)
    base_date = first_dep.date() if first_dep else search_date
    return Flight(
        price=int(price),
        currency=currency,
        airlines=list(getattr(raw, "airlines", None) or []),
        airline_code=airline_type if airline_type and airline_type != "multi" else None,
        stops=max(0, len(segments) - 1),
        duration_min=total,
        dep_time=first_dep.strftime("%H:%M") if first_dep else None,
        arr_time=last_arr.strftime("%H:%M") if last_arr else None,
        arr_day_offset=(last_arr.date() - base_date).days if last_arr else None,
        layovers=[s.to_airport for s in segments[:-1] if s.to_airport],
        segments=segments,
    )


def filter_flights(
    flights: list[Flight],
    *,
    max_stops: int | None,
    max_duration_h: float | None,
    exclude_airlines: list[str],
) -> list[Flight]:
    """Apply route filters after fetching, cheapest first."""
    excluded = {a.strip().lower() for a in exclude_airlines}
    kept = []
    for f in flights:
        if max_stops is not None and f.stops > max_stops:
            continue
        if (
            max_duration_h is not None
            and f.duration_min is not None
            and f.duration_min > max_duration_h * 60
        ):
            continue
        names = {a.lower() for a in f.airlines}
        if f.airline_code:
            names.add(f.airline_code.lower())
        if excluded & names:
            continue
        kept.append(f)
    return sorted(kept, key=lambda f: f.price)
