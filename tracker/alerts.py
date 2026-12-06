"""Alert rules (new_low, target_price, scraper_down) and dedupe state.

Pure logic: takes the latest snapshot and state, returns message parts and the
new state. Sending happens in telegram.py; the caller saves the state only
after a successful send.
"""

from __future__ import annotations

import copy
import datetime as dt
import html
from dataclasses import dataclass, field
from typing import Any

from .config import Config, Route
from .storage import entry_price

TH_WEEKDAYS = ["จ.", "อ.", "พ.", "พฤ.", "ศ.", "ส.", "อา."]
TH_MONTHS = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.",
             "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."]  # fmt: skip


def th_date(iso: str) -> str:
    """'2027-03-12' -> 'ศ. 12 มี.ค. 27'"""
    d = dt.date.fromisoformat(iso)
    return f"{TH_WEEKDAYS[d.weekday()]} {d.day} {TH_MONTHS[d.month - 1]} {d.year % 100:02d}"


def baht(n: int | float) -> str:
    return f"฿{round(n):,}"


@dataclass
class Offer:
    date: str
    price: int
    airlines: list[str]
    stops: int | None
    booking_url: str | None

    def line(self) -> str:
        stops = "บินตรง" if self.stops == 0 else f"{self.stops} stop" if self.stops else ""
        bits = [th_date(self.date), " + ".join(self.airlines), stops]
        return " · ".join(html.escape(b) for b in bits if b)


@dataclass
class AlertResult:
    messages: list[str] = field(default_factory=list)  # HTML parts, one per alert
    state: dict[str, Any] = field(default_factory=dict)

    @property
    def text(self) -> str:
        return "\n\n".join(self.messages)


def _baseline(best: Offer, route: Route, now: dt.datetime) -> dict[str, Any]:
    """The price new lows are compared with, tagged with the search it came from."""
    return {
        "price": best.price,
        "depart_date": best.date,
        "search": route.search_key,
        "observed_at": now.isoformat(timespec="seconds"),
    }


def current_offers(route: Route, latest: dict[str, Any], today: dt.date) -> list[Offer]:
    """Cheapest flight per upcoming departure date, cheapest first."""
    offers = []
    for date_str, entry in latest.get("dates", {}).items():
        date = dt.date.fromisoformat(date_str)
        if date < today or not (route.depart_from <= date <= route.depart_to):
            continue
        flights = entry.get("flights") or []
        if not flights or entry.get("search", route.search_key) != route.search_key:
            continue
        f = flights[0]
        offers.append(
            Offer(date_str, entry_price(entry), f.get("airlines") or [], f.get("stops"),
                  entry.get("booking_url"))
        )  # fmt: skip
    return sorted(offers, key=lambda o: (o.price, o.date))


def _links(route: Route, offer: Offer, dashboard_url: str | None) -> str:
    links = []
    if dashboard_url:
        url = f"{dashboard_url.rstrip('/')}/#/{route.key}/{offer.date}"
        links.append(f'<a href="{html.escape(url)}">ดูใน dashboard</a>')
    if offer.booking_url:
        links.append(f'<a href="{html.escape(offer.booking_url)}">Google Flights</a>')
    return " · ".join(links)


def evaluate(
    cfg: Config,
    latest_by_route: dict[str, dict[str, Any]],
    state: dict[str, Any],
    *,
    now: dt.datetime,
    dashboard_url: str | None = None,
    scrape_failed: bool = False,
    run_url: str | None = None,
) -> AlertResult:
    today = now.date()
    new_state = copy.deepcopy(state)
    routes_state = new_state.setdefault("routes", {})
    result = AlertResult(state=new_state)

    for route in cfg.routes:
        if not route.enabled:
            continue
        offers = current_offers(route, latest_by_route.get(route.key, {}), today)
        rs = routes_state.setdefault(route.key, {})
        # forget target alerts for dates that have departed
        sent = {d: p for d, p in rs.get("target_sent", {}).items() if d >= today.isoformat()}
        rs["target_sent"] = sent
        if not offers:
            continue
        best = offers[0]
        header = f"✈️ <b>{html.escape(route.name)}</b> ({route.origin}→{route.destination})"
        parts: list[str] = []

        # --- new_low --------------------------------------------------------
        low = rs.get("low")
        if low and low.get("search", route.search_key) != route.search_key:
            low = None  # the search changed (airports, stops...): a new baseline
        if low and low.get("depart_date", "") < today.isoformat():
            # the previous low's date has departed: restart the baseline quietly
            low = None
            rs["low"] = _baseline(best, route, now)
        elif route.alert.notify_new_low:
            threshold = low["price"] * (1 - route.alert.min_drop_pct / 100) if low else None
            if low is None or (best.price < low["price"] and best.price <= threshold):
                if low is None:
                    others = sum(1 for o in offers[1:] if o.price == best.price)
                    title = f"🔻 ราคาต่ำสุดที่เจอตอนนี้ {baht(best.price)}"
                    more = f"และอีก {others} วันที่ราคาเท่ากัน" if others else ""
                else:
                    others = sum(1 for o in offers[1:] if o.price < low["price"])
                    title = f"🔻 ต่ำสุดใหม่ {baht(best.price)} (เดิม {baht(low['price'])})"
                    more = f"และอีก {others} วันที่ต่ำกว่าเดิม" if others else ""
                parts.append("\n".join(x for x in [title, best.line(), more] if x))
                rs["low"] = _baseline(best, route, now)
        if not route.alert.notify_new_low and (low is None or best.price < low["price"]):
            rs["low"] = _baseline(best, route, now)

        # --- target_price ---------------------------------------------------
        target = route.alert.target_price
        if target is not None:
            hits = [o for o in offers if o.price <= target]
            fresh = [o for o in hits if o.date not in sent or o.price < sent[o.date]]
            if fresh:
                top = fresh[0]
                others = len(fresh) - 1
                lines = [f"🎯 ต่ำกว่าเป้า {baht(target)}: {baht(top.price)}", top.line()]
                if others:
                    lines.append(f"และอีก {others} วันที่ต่ำกว่าเป้า")
                parts.append("\n".join(lines))
            for o in hits:
                sent[o.date] = min(o.price, sent.get(o.date, o.price))

        if parts:
            result.messages.append(
                "\n\n".join([header, *parts]) + "\n" + _links(route, best, dashboard_url)
            )

    # --- scraper_down (at most once per day) ---------------------------------
    run = new_state.get("last_run") or {}
    down = run.get("health") == "down"
    alerts_state = new_state.setdefault("alerts", {})
    if (down or scrape_failed) and alerts_state.get("scraper_down_date") != today.isoformat():
        if down:
            msg = (f"⚠️ <b>scraper พัง</b>: ค้นสำเร็จ {run.get('succeeded', 0)}/"
                   f"{run.get('planned', 0)} วัน")  # fmt: skip
        else:
            msg = "⚠️ <b>workflow ล้ม</b>: scrape ไม่จบ"
        if run_url:
            msg += f'\n<a href="{html.escape(run_url)}">ดู log</a>'
        result.messages.append(msg)
        alerts_state["scraper_down_date"] = today.isoformat()

    return result
