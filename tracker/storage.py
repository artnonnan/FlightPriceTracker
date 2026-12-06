"""Read and write data/ (history CSV, latest snapshot, state)."""

from __future__ import annotations

import csv
import datetime as dt
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .scrape import DateResult

BKK = dt.timezone(dt.timedelta(hours=7), "Asia/Bangkok")  # no DST in Thailand

HISTORY_COLUMNS = [
    "observed_at",
    "depart_date",
    "min_price",
    "currency",
    "airline",
    "stops",
    "duration_min",
    "dep_time",
    "arr_time",
    "n_results",
    "price_level",
    "status",
    "tab_price",  # Google's "Cheapest from" price when it was below every listed flight
    "search",  # Route.search_key: rows are compared only within the same search
    "quality",  # "" = good; "invalid:<reason>" = known bad, kept but never used
]

# The cheapest few flights of every search, kept for good (data/flights).
FLIGHT_COLUMNS = [
    "observed_at",
    "depart_date",
    "rank",
    "price",
    "currency",
    "airlines",
    "airline_code",
    "from_airport",
    "to_airport",
    "stops",
    "layovers",
    "dep_time",
    "arr_time",
    "arr_day_offset",
    "duration_min",
    "search",
    "quality",
]


def now_bkk() -> dt.datetime:
    return dt.datetime.now(BKK).replace(microsecond=0)


def history_row(
    observed_at: dt.datetime, result: DateResult, currency: str, search: str = ""
) -> dict[str, Any]:
    f = result.cheapest
    arr = None
    if f and f.arr_time:
        arr = f.arr_time + (f"+{f.arr_day_offset}" if f.arr_day_offset else "")
    return {
        "observed_at": observed_at.isoformat(timespec="seconds"),
        "depart_date": result.depart_date.isoformat(),
        "min_price": result.min_price if f else "",
        "currency": f.currency if f else currency,
        "airline": "+".join(f.airlines) if f else "",
        "stops": f.stops if f else "",
        "duration_min": f.duration_min if f and f.duration_min is not None else "",
        "dep_time": f.dep_time or "" if f else "",
        "arr_time": arr or "",
        "n_results": len(result.flights) if result.succeeded else "",
        "price_level": f.price_level or "" if f else "",
        "status": result.status,
        "tab_price": result.tab_price if f and result.tab_price is not None else "",
        "search": search,
        "quality": "",
    }


def flight_rows(
    observed_at: dt.datetime, result: DateResult, search: str = "", top_n: int = 5
) -> list[dict[str, Any]]:
    rows = []
    for rank, f in enumerate(result.flights[:top_n], start=1):
        segs = f.segments
        rows.append(
            {
                "observed_at": observed_at.isoformat(timespec="seconds"),
                "depart_date": result.depart_date.isoformat(),
                "rank": rank,
                "price": f.price,
                "currency": f.currency,
                "airlines": "+".join(f.airlines),
                "airline_code": f.airline_code or "",
                "from_airport": (segs[0].from_airport if segs else None) or "",
                "to_airport": (segs[-1].to_airport if segs else None) or "",
                "stops": f.stops,
                "layovers": "+".join(f.layovers),
                "dep_time": f.dep_time or "",
                "arr_time": f.arr_time or "",
                "arr_day_offset": f.arr_day_offset if f.arr_day_offset is not None else "",
                "duration_min": f.duration_min if f.duration_min is not None else "",
                "search": search,
                "quality": "",
            }
        )
    return rows


def is_valid(row: dict[str, Any]) -> bool:
    return not (row.get("quality") or "").startswith("invalid")


def _append_csv(path: Path, columns: list[str], rows: list[dict[str, Any]]) -> None:
    """Append rows; a file written with older columns is upgraded first (never dropped)."""
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        with path.open(newline="", encoding="utf-8") as fh:
            header = next(csv.reader(fh), None)
        if header and header != columns:
            old = read_csv(path)
            extra = [c for c in header if c not in columns]
            write_csv(path, columns + extra, old)
            columns = columns + extra
    new = not path.exists() or path.stat().st_size == 0
    with path.open("a", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns, lineterminator="\n", restval="")
        if new:
            writer.writeheader()
        writer.writerows(rows)


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def write_csv(path: Path, columns: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns, lineterminator="\n", restval="")
        writer.writeheader()
        writer.writerows(rows)


def entry_price(entry: dict[str, Any]) -> int | None:
    """Lowest price of a data/latest date entry (the Cheapest tab's, if lower)."""
    flights = entry.get("flights") or []
    if not flights:
        return None
    price = flights[0]["price"]
    tab = entry.get("tab_price")
    return min(price, tab) if isinstance(tab, int) else price


class Storage:
    def __init__(self, root: Path):
        self.root = root
        self._latest: dict[str, dict[str, Any]] = {}

    # --- history -------------------------------------------------------------

    def history_path(self, route_key: str, observed_at: dt.datetime) -> Path:
        return self.root / "history" / route_key / f"{observed_at:%Y-%m}.csv"

    def flights_path(self, route_key: str, observed_at: dt.datetime) -> Path:
        return self.root / "flights" / route_key / f"{observed_at:%Y-%m}.csv"

    def append_history(
        self,
        route_key: str,
        observed_at: dt.datetime,
        result: DateResult,
        currency: str,
        search: str = "",
        top_n: int = 5,
    ) -> None:
        """Append one search to history (cheapest) and flights (cheapest top_n). Never rewrites."""
        _append_csv(
            self.history_path(route_key, observed_at),
            HISTORY_COLUMNS,
            [history_row(observed_at, result, currency, search)],
        )
        _append_csv(
            self.flights_path(route_key, observed_at),
            FLIGHT_COLUMNS,
            flight_rows(observed_at, result, search, top_n),
        )

    def read_history(
        self, route_key: str, search: str | None = None, include_invalid: bool = False
    ) -> list[dict[str, str]]:
        """History rows, oldest file first. `search` keeps only rows of that search."""
        return self._read_rows("history", route_key, search, include_invalid)

    def read_flights(
        self, route_key: str, search: str | None = None, include_invalid: bool = False
    ) -> list[dict[str, str]]:
        return self._read_rows("flights", route_key, search, include_invalid)

    def _read_rows(
        self, kind: str, route_key: str, search: str | None, include_invalid: bool
    ) -> list[dict[str, str]]:
        rows: list[dict[str, str]] = []
        for path in sorted((self.root / kind / route_key).glob("*.csv")):
            rows.extend(read_csv(path))
        if search is not None:
            rows = [r for r in rows if r.get("search", "") == search]
        if not include_invalid:
            rows = [r for r in rows if is_valid(r)]
        return rows

    # --- latest snapshot -----------------------------------------------------

    def latest_path(self, route_key: str) -> Path:
        return self.root / "latest" / f"{route_key}.json"

    def load_latest(self, route_key: str) -> dict[str, Any]:
        if route_key not in self._latest:
            path = self.latest_path(route_key)
            data = _read_json(path) or {"route": route_key, "dates": {}}
            self._latest[route_key] = data
        return self._latest[route_key]

    def last_checked(self, route_key: str, date: dt.date) -> str | None:
        entry = self.load_latest(route_key)["dates"].get(date.isoformat())
        return entry.get("checked_at") if entry else None

    def recently_empty(
        self,
        route_key: str,
        date: dt.date,
        now: dt.datetime,
        hours: float = 24,
        search: str | None = None,
    ) -> bool:
        """True if the last search for this date found no flights less than `hours` ago."""
        entry = self.load_latest(route_key)["dates"].get(date.isoformat())
        if not entry or entry.get("status") != "empty" or not entry.get("checked_at"):
            return False
        if search is not None and entry.get("search", search) != search:
            return False  # searched with other settings: does not count
        checked = dt.datetime.fromisoformat(entry["checked_at"])
        return now - checked < dt.timedelta(hours=hours)

    def update_latest(
        self,
        route_key: str,
        observed_at: dt.datetime,
        result: DateResult,
        keep_top_n: int,
        booking_url: str,
        search: str = "",
    ) -> None:
        """Overwrite one date's entry; failed searches keep the previous entry."""
        if not result.succeeded:
            return
        data = self.load_latest(route_key)
        data["dates"][result.depart_date.isoformat()] = {
            "checked_at": observed_at.isoformat(timespec="seconds"),
            "status": result.status,
            "n_raw": result.n_raw,
            "booking_url": booking_url,
            "insight": asdict(result.insight) if result.insight else None,
            "tab_price": result.tab_price,
            "search": search,
            "flights": [f.to_dict() for f in result.flights[:keep_top_n]],
        }
        data["dates"] = dict(sorted(data["dates"].items()))
        data["updated_at"] = observed_at.isoformat(timespec="seconds")
        _write_json(self.latest_path(route_key), data)

    # --- state ---------------------------------------------------------------

    @property
    def state_path(self) -> Path:
        return self.root / "state.json"

    def load_state(self) -> dict[str, Any]:
        return _read_json(self.state_path) or {}

    def save_state(self, state: dict[str, Any]) -> None:
        _write_json(self.state_path, state)


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    text = json.dumps(data, ensure_ascii=False, indent=1) + "\n"
    tmp.write_text(text, encoding="utf-8", newline="\n")  # LF on Windows too
    tmp.replace(path)
