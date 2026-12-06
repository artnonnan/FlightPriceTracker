"""data/ -> site/data/*.json for the static dashboard."""

from __future__ import annotations

import datetime as dt
import json
import shutil
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

from .config import Config, Route
from .storage import Storage, entry_price

SPARKLINE_DAYS = 30


def _int(value: str | None) -> int | None:
    try:
        return int(value) if value not in (None, "") else None
    except ValueError:
        return None


def _quantile(values: list[int], q: float) -> float | None:
    if not values:
        return None
    if len(values) == 1:
        return float(values[0])
    return statistics.quantiles(values, n=100, method="inclusive")[round(q * 100) - 1]


def build_route(route: Route, storage: Storage, today: dt.date) -> dict[str, Any]:
    """Return {"summary": ..., "files": {relative path: data}} for one route."""
    # Only data of the route's current search: rows from other airports or filters
    # (and rows marked invalid) stay in data/ but are not compared.
    search = route.search_key
    latest_all = storage.load_latest(route.key)
    latest = {
        **latest_all,
        "dates": {
            d: e
            for d, e in latest_all.get("dates", {}).items()
            if e.get("search", search) == search
        },
    }
    history = storage.read_history(route.key, search=search)

    # --- calendar: latest cheapest price per upcoming departure date --------
    calendar = []
    for date_str, entry in sorted(latest.get("dates", {}).items()):
        date = dt.date.fromisoformat(date_str)
        if date < today or not (route.depart_from <= date <= route.depart_to):
            continue
        cheapest = entry["flights"][0] if entry.get("flights") else None
        calendar.append(
            {
                "date": date_str,
                "price": entry_price(entry),
                "airlines": cheapest["airlines"] if cheapest else [],
                "stops": cheapest["stops"] if cheapest else None,
                "status": entry.get("status"),
                "checked_at": entry.get("checked_at"),
                "price_level": (entry.get("insight") or {}).get("level"),
            }
        )
    prices = [c["price"] for c in calendar if c["price"] is not None]
    cheap_max = _quantile(prices, 0.25)
    expensive_min = _quantile(prices, 0.75)
    for c in calendar:
        p = c["price"]
        if p is None:
            c["tier"] = None
        elif cheap_max is not None and p <= cheap_max:
            c["tier"] = "cheap"
        elif expensive_min is not None and p >= expensive_min:
            c["tier"] = "expensive"
        else:
            c["tier"] = "normal"

    # --- trend: cheapest price of the route per collection day --------------
    by_day: dict[str, dict[str, Any]] = {}
    by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
    all_time_low: dict[str, Any] | None = None
    for row in history:
        price = _int(row.get("min_price"))
        by_date[row["depart_date"]].append(
            {
                "observed_at": row["observed_at"],
                "price": price,
                "status": row["status"],
                "airline": row.get("airline") or None,
            }
        )
        if price is None:
            continue
        day = row["observed_at"][:10]
        if day not in by_day or price < by_day[day]["price"]:
            by_day[day] = {"day": day, "price": price, "depart_date": row["depart_date"]}
        if all_time_low is None or price < all_time_low["price"]:
            all_time_low = {
                "price": price,
                "depart_date": row["depart_date"],
                "observed_at": row["observed_at"],
                "airline": row.get("airline") or None,
            }
    trend = [by_day[d] for d in sorted(by_day)]

    current = min(
        (c for c in calendar if c["price"] is not None),
        key=lambda c: c["price"],
        default=None,
    )
    checked = [c["checked_at"] for c in calendar if c["checked_at"]]

    files: dict[str, Any] = {
        "calendar.json": {
            "route": route.key,
            "target_price": route.alert.target_price,
            "currency": route.currency,
            "tiers": {"cheap_max": cheap_max, "expensive_min": expensive_min},
            "dates": calendar,
        },
        "trend.json": {"route": route.key, "currency": route.currency, "days": trend},
    }
    for date_str in sorted(set(by_date) | set(latest.get("dates", {}))):
        entry = latest.get("dates", {}).get(date_str)
        files[f"dates/{date_str}.json"] = {
            "route": route.key,
            "date": date_str,
            "currency": route.currency,
            "history": by_date.get(date_str, []),
            "latest": entry,
        }

    summary = {
        "key": route.key,
        "name": route.name,
        "from": route.origin,
        "to": route.destination,
        "enabled": route.enabled,
        "depart_from": route.depart_from.isoformat(),
        "depart_to": route.depart_to.isoformat(),
        "active": route.enabled and bool(route.depart_dates(today)),
        "currency": route.currency,
        "adults": route.adults,
        "target_price": route.alert.target_price,
        "current_min": current,
        "all_time_low": all_time_low,
        "last_checked": max(checked) if checked else None,
        "n_dates": len(calendar),
        "n_priced": len(prices),
        "sparkline": trend[-SPARKLINE_DAYS:],
    }
    return {"summary": summary, "files": files}


def build(cfg: Config, storage: Storage, out: Path, today: dt.date, now: dt.datetime) -> int:
    """Write site/data. Returns the number of files written."""
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    routes = []
    written = 0
    for route in cfg.routes:
        has_data = (
            storage.latest_path(route.key).exists()
            or (storage.root / "history" / route.key).exists()
        )
        if not route.enabled and not has_data:
            continue
        built = build_route(route, storage, today)
        routes.append(built["summary"])
        for rel, data in built["files"].items():
            _write(out / route.key / rel, data)
            written += 1

    index = {
        "generated_at": now.isoformat(timespec="seconds"),
        "last_run": storage.load_state().get("last_run"),
        "routes": routes,
    }
    _write(out / "index.json", index)
    return written + 1


def _write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
