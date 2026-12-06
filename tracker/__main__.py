"""CLI: python -m tracker scrape [--route KEY] [--dry-run] [--limit N] | build"""

from __future__ import annotations

import argparse
import os
import random
import sys
import time
from pathlib import Path

from .build import build
from .config import ConfigError, load_config
from .scrape import DEFAULT_MAX_REQUESTS, options_for, parse_delay, plan_requests, run_scrape
from .source import google_flights_url
from .storage import Storage, now_bkk

ROOT = Path(__file__).resolve().parent.parent


def cmd_scrape(args: argparse.Namespace) -> int:
    cfg = load_config(Path(args.config))
    if args.route:
        routes = [cfg.route(args.route)]
    else:
        routes = [r for r in cfg.routes if r.enabled]

    storage = Storage(Path(args.data))
    started = now_bkk()
    rng = random.Random()
    max_requests = int(os.environ.get("MAX_REQUESTS_PER_RUN", DEFAULT_MAX_REQUESTS))
    if args.limit:
        max_requests = min(max_requests, args.limit)
    plan = plan_requests(routes, started.date(), storage.last_checked, max_requests, rng)
    print(
        f"run {started.isoformat()} · {len(plan)} searches · routes "
        f"{[r.key for r in routes]}{' · DRY RUN' if args.dry_run else ''}"
    )

    rows = 0

    def on_result(route, result):
        nonlocal rows
        if args.dry_run:
            return
        storage.append_history(route.key, started, result, route.currency)
        rows += 1
        url = google_flights_url(
            route.origin, route.destination, result.depart_date, options_for(route)
        )
        storage.update_latest(route.key, started, result, route.keep_top_n, url)

    summary = run_scrape(
        plan,
        started_at=started,
        on_result=on_result,
        now=now_bkk,
        sleep=time.sleep,
        rng=rng,
        delay_s=parse_delay(os.environ.get("REQUEST_DELAY_S")),
    )
    report = summary.to_dict()
    report["rows"] = rows
    print(
        f"done: health={report['health']} ok={report['ok']} filtered={report['filtered']} "
        f"empty={report['empty']} error={report['error']} skipped={report['skipped']} "
        f"rows={rows}"
    )

    if not args.dry_run:
        state = storage.load_state()
        state["last_run"] = report
        storage.save_state(state)

    if out := os.environ.get("GITHUB_OUTPUT"):
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(f"rows={rows}\nhealth={report['health']}\n")
    if report["health"] == "down":
        print("scraper is down: fewer than half the dates succeeded or none had flights")
        return 1
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    cfg = load_config(Path(args.config))
    now = now_bkk()
    n = build(cfg, Storage(Path(args.data)), Path(args.out), now.date(), now)
    print(f"built {n} files into {args.out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tracker")
    parser.add_argument("--config", default=str(ROOT / "config" / "routes.yaml"))
    parser.add_argument("--data", default=str(ROOT / "data"))
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("scrape", help="search all enabled routes and store results")
    p.add_argument("--route", help="only this route key (even if disabled)")
    p.add_argument("--dry-run", action="store_true", help="search but write nothing")
    p.add_argument("--limit", type=int, help="search at most N dates (for testing)")
    p.set_defaults(func=cmd_scrape)

    p = sub.add_parser("build", help="summarise data/ into site/data/ for the dashboard")
    p.add_argument("--out", default=str(ROOT / "site" / "data"))
    p.set_defaults(func=cmd_build)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except ConfigError as e:
        print(f"config error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
