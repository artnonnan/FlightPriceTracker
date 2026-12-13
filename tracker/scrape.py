"""Walk departure dates: pacing, retries, consecutive-failure stop, run health."""

from __future__ import annotations

import datetime as dt
import random
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from .config import Route
from .source import Flight, PriceInsight, SearchOptions, filter_flights, search_one_way

RETRY_WAITS_S = (15, 60)
MAX_CONSECUTIVE_FAILURES = 5
DEFAULT_DELAY_S = (4.0, 9.0)
DEFAULT_MAX_REQUESTS = 200

SearchFn = Callable[[str, str, dt.date, SearchOptions], list[Flight]]


@dataclass
class DateResult:
    route_key: str
    depart_date: dt.date
    status: str  # ok | filtered | empty | error
    flights: list[Flight] = field(default_factory=list)  # after filters, cheapest first
    n_raw: int = 0  # flights Google returned before filters
    error: str | None = None
    insight: PriceInsight | None = None
    # Google's own cheapest price differs from the cheapest flight we parsed
    # (before our filters): a sign the parser is missing flights.
    mismatch: bool = False
    # Google's "Cheapest from" price when it is below every flight we parsed.
    # Only set when our filters removed nothing cheaper (so the fare passes them).
    tab_price: int | None = None

    @property
    def cheapest(self) -> Flight | None:
        return self.flights[0] if self.flights else None

    @property
    def min_price(self) -> int | None:
        """The lowest price found for this date: the Cheapest tab's, if lower."""
        if self.cheapest is None:
            return None
        return min(self.cheapest.price, self.tab_price or self.cheapest.price)

    @property
    def succeeded(self) -> bool:
        return self.status != "error"


@dataclass
class RouteSummary:
    planned: int = 0
    ok: int = 0
    filtered: int = 0
    empty: int = 0
    error: int = 0
    skipped: int = 0
    mismatch: int = 0
    stopped: bool = False

    @property
    def succeeded(self) -> int:
        return self.ok + self.filtered + self.empty


@dataclass
class RunSummary:
    started_at: dt.datetime
    finished_at: dt.datetime | None = None
    routes: dict[str, RouteSummary] = field(default_factory=dict)

    def totals(self) -> RouteSummary:
        t = RouteSummary()
        for r in self.routes.values():
            for name in ("planned", "ok", "filtered", "empty", "error", "skipped", "mismatch"):
                setattr(t, name, getattr(t, name) + getattr(r, name))
        return t

    @property
    def mostly_failed(self) -> bool:
        """Fewer than half the planned dates were searched successfully."""
        t = self.totals()
        return t.planned > 0 and t.succeeded / t.planned < 0.5

    @property
    def health(self) -> str:
        """ok | partial | down | idle (nothing to search)."""
        t = self.totals()
        if t.planned == 0:
            return "idle"
        if t.succeeded / t.planned < 0.5 or t.ok == 0:
            return "down"
        if t.succeeded < t.planned:
            return "partial"
        return "ok"

    def to_dict(self) -> dict:
        t = self.totals()
        return {
            "started_at": self.started_at.isoformat(timespec="seconds"),
            "finished_at": self.finished_at.isoformat(timespec="seconds")
            if self.finished_at
            else None,
            "health": self.health,
            "planned": t.planned,
            "succeeded": t.succeeded,
            "ok": t.ok,
            "filtered": t.filtered,
            "empty": t.empty,
            "error": t.error,
            "skipped": t.skipped,
            "mismatch": t.mismatch,
            "routes": {k: {**vars(v)} for k, v in self.routes.items()},
        }


def merge_reports(reports: list[dict]) -> dict | None:
    """Combine per-route run reports (parallel jobs) into one run report."""
    if not reports:
        return None
    routes: dict[str, RouteSummary] = {}
    for rep in reports:
        for key, values in rep.get("routes", {}).items():
            routes[key] = RouteSummary(**values)
    starts = [rep["started_at"] for rep in reports]
    ends = [rep.get("finished_at") or rep["started_at"] for rep in reports]
    summary = RunSummary(
        started_at=dt.datetime.fromisoformat(min(starts)),
        finished_at=dt.datetime.fromisoformat(max(ends)),
        routes=routes,
    )
    merged = summary.to_dict()
    merged["rows"] = sum(rep.get("rows", 0) for rep in reports)
    return merged


def parse_delay(text: str | None) -> tuple[float, float]:
    """'4-9' -> (4.0, 9.0); '5' -> (5.0, 5.0)."""
    if not text:
        return DEFAULT_DELAY_S
    lo, _, hi = text.partition("-")
    low, high = float(lo), float(hi or lo)
    if low < 0 or high < low:
        raise ValueError(f"bad REQUEST_DELAY_S {text!r}")
    return low, high


def plan_requests(
    routes: Iterable[Route],
    today: dt.date,
    last_checked: Callable[[str, dt.date], str | None],
    max_requests: int,
    rng: random.Random,
    recently_empty: Callable[[str, dt.date], bool] = lambda key, date: False,
) -> list[tuple[Route, dt.date]]:
    """All (route, date) pairs in random order, capped at max_requests.

    Dates whose last search found no flights at all (schedule not open yet)
    are skipped until that result is a day old. Over the cap, dates never
    checked come first, then the ones checked longest ago.
    """
    items = [(r, d) for r in routes for d in r.depart_dates(today) if not recently_empty(r.key, d)]
    rng.shuffle(items)
    if len(items) > max_requests:
        items.sort(key=lambda it: last_checked(it[0].key, it[1]) or "")
        items = items[:max_requests]
        rng.shuffle(items)
    return items


def options_for(route: Route) -> SearchOptions:
    return SearchOptions(
        currency=route.currency,
        language=route.language,
        adults=route.adults,
        seat=route.seat,
        max_stops=route.max_stops,
    )


def search_with_retry(
    route: Route,
    date: dt.date,
    search: SearchFn,
    sleep: Callable[[float], None],
    log: Callable[[str], None],
) -> DateResult:
    opts = options_for(route)
    waits = (*RETRY_WAITS_S, None)
    for attempt, wait in enumerate(waits, start=1):
        try:
            raw = search(route.origin, route.destination, date, opts)
        except Exception as e:  # noqa: BLE001 - any failure means retry
            msg = f"{type(e).__name__}: {e}"[:300]
            if wait is None:
                return DateResult(route.key, date, "error", error=msg)
            log(f"  {route.key} {date} attempt {attempt} failed ({msg}); retry in {wait}s")
            sleep(wait)
            continue
        kept = filter_flights(
            raw,
            max_stops=route.max_stops,
            max_duration_h=route.max_duration_h,
            exclude_airlines=route.exclude_airlines,
        )
        status = "ok" if kept else ("filtered" if raw else "empty")
        insight = getattr(raw, "insight", None)
        mismatch = False
        if insight and insight.google_lowest is not None and raw:
            ours = min(f.price for f in raw)
            mismatch = ours != insight.google_lowest
            if mismatch:
                log(
                    f"  !! {route.key} {date}: Google says cheapest is "
                    f"{insight.google_lowest:,} but we parsed {ours:,}"
                )
        tab_price = None
        if kept and insight and insight.cheapest_tab is not None:
            ours = min(f.price for f in raw)
            if insight.cheapest_tab < ours and kept[0].price == ours:
                tab_price = insight.cheapest_tab
                log(
                    f"  {route.key} {date}: Cheapest tab says {tab_price:,}, "
                    f"listed flights start at {ours:,}"
                )
        if kept and insight:
            kept[0].price_level = insight.level
        return DateResult(
            route.key,
            date,
            status,
            flights=kept,
            n_raw=len(raw),
            insight=insight,
            mismatch=mismatch,
            tab_price=tab_price,
        )
    raise AssertionError("unreachable")


def progress(index: int, total: int, started_at: dt.datetime, current: dt.datetime) -> str:
    width = len(str(total))
    pct = index * 100 // total if total else 100
    elapsed = max((current - started_at).total_seconds(), 0.0)
    left = int(elapsed / index * (total - index)) if index else 0
    eta = f"{left // 60}m{left % 60:02d}s" if index < total else "done"
    return f"[{index:>{width}}/{total} {pct:>3}% eta {eta}]"


def run_scrape(
    plan: list[tuple[Route, dt.date]],
    *,
    started_at: dt.datetime,
    on_result: Callable[[Route, DateResult], None],
    now: Callable[[], dt.datetime],
    search: SearchFn = search_one_way,
    sleep: Callable[[float], None],
    rng: random.Random,
    delay_s: tuple[float, float] = DEFAULT_DELAY_S,
    log: Callable[[str], None] = print,
) -> RunSummary:
    summary = RunSummary(started_at=started_at)
    streak: dict[str, int] = {}
    first = True
    total = len(plan)
    for index, (route, date) in enumerate(plan, start=1):
        rs = summary.routes.setdefault(route.key, RouteSummary())
        rs.planned += 1
        if rs.stopped:
            rs.skipped += 1
            continue
        if not first:
            sleep(rng.uniform(*delay_s))
        first = False

        result = search_with_retry(route, date, search, sleep, log)
        setattr(rs, result.status, getattr(rs, result.status) + 1)
        rs.mismatch += result.mismatch
        cheapest = result.cheapest
        price = f"{cheapest.price:,} {cheapest.currency}" if cheapest else "-"
        bar = progress(index, total, started_at, now())
        log(f"{bar} {route.key} {date} {result.status:<8} {price}")
        on_result(route, result)

        if result.succeeded:
            streak[route.key] = 0
        else:
            streak[route.key] = streak.get(route.key, 0) + 1
            if streak[route.key] >= MAX_CONSECUTIVE_FAILURES:
                rs.stopped = True
                log(
                    f"!! {route.key}: {MAX_CONSECUTIVE_FAILURES} failures in a row, "
                    "stopping this route for this run"
                )
    summary.finished_at = now()
    return summary
