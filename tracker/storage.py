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
]


def now_bkk() -> dt.datetime:
    return dt.datetime.now(BKK).replace(microsecond=0)


def history_row(observed_at: dt.datetime, result: DateResult, currency: str) -> dict[str, Any]:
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
    }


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

    def append_history(
        self, route_key: str, observed_at: dt.datetime, result: DateResult, currency: str
    ) -> None:
        path = self.history_path(route_key, observed_at)
        path.parent.mkdir(parents=True, exist_ok=True)
        new = not path.exists()
        with path.open("a", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=HISTORY_COLUMNS, lineterminator="\n")
            if new:
                writer.writeheader()
            writer.writerow(history_row(observed_at, result, currency))

    def read_history(self, route_key: str) -> list[dict[str, str]]:
        rows: list[dict[str, str]] = []
        folder = self.root / "history" / route_key
        for path in sorted(folder.glob("*.csv")):
            with path.open(newline="", encoding="utf-8") as fh:
                rows.extend(csv.DictReader(fh))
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
        self, route_key: str, date: dt.date, now: dt.datetime, hours: float = 24
    ) -> bool:
        """True if the last search for this date found no flights less than `hours` ago."""
        entry = self.load_latest(route_key)["dates"].get(date.isoformat())
        if not entry or entry.get("status") != "empty" or not entry.get("checked_at"):
            return False
        checked = dt.datetime.fromisoformat(entry["checked_at"])
        return now - checked < dt.timedelta(hours=hours)

    def update_latest(
        self,
        route_key: str,
        observed_at: dt.datetime,
        result: DateResult,
        keep_top_n: int,
        booking_url: str,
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
