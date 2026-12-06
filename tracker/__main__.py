"""CLI: python -m tracker scrape [--route KEY] [--dry-run] [--limit N] | alert | build"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
from pathlib import Path

from . import telegram
from .alerts import evaluate
from .build import build
from .config import ConfigError, json_schema, load_config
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
    plan = plan_requests(
        routes,
        started.date(),
        storage.last_checked,
        max_requests,
        rng,
        recently_empty=lambda key, date: storage.recently_empty(key, date, started),
    )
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
        f"mismatch={report['mismatch']} "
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


def dashboard_url() -> str | None:
    if url := os.environ.get("DASHBOARD_URL"):
        return url
    repo = os.environ.get("GITHUB_REPOSITORY")  # "owner/name" inside Actions
    if repo and "/" in repo:
        owner, name = repo.split("/", 1)
        return f"https://{owner.lower()}.github.io/{name}/"
    return None


def cmd_alert(args: argparse.Namespace) -> int:
    cfg = load_config(Path(args.config))
    storage = Storage(Path(args.data))
    state = storage.load_state()
    latest = {r.key: storage.load_latest(r.key) for r in cfg.routes if r.enabled}
    result = evaluate(
        cfg,
        latest,
        state,
        now=now_bkk(),
        dashboard_url=dashboard_url(),
        scrape_failed=args.scrape_failed,
        run_url=args.run_url,
    )
    if not result.messages:
        print("no alerts")
        if not args.dry_run:
            storage.save_state(result.state)  # keeps baselines and pruning current
        return 0
    print(result.text)
    if args.dry_run:
        print("(dry run: not sent, state unchanged)")
        return 0
    creds = telegram.credentials()
    if creds is None:
        print("TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID not set: skipping send")
        storage.save_state(result.state)
        return 0
    try:
        telegram.send(result.text, *creds)
    except telegram.TelegramError as e:
        print(f"send failed, will retry next run: {e}", file=sys.stderr)
        return 1
    storage.save_state(result.state)
    print(f"sent {len(result.messages)} alert(s)")
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    cfg = load_config(Path(args.config))
    now = now_bkk()
    n = build(cfg, Storage(Path(args.data)), Path(args.out), now.date(), now)
    print(f"built {n} files into {args.out}")
    return 0


def cmd_schema(args: argparse.Namespace) -> int:
    path = Path(args.config).with_name("routes.schema.json")
    text = json.dumps(json_schema(), ensure_ascii=False, indent=2) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {path}")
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

    p = sub.add_parser("alert", help="check alert rules and send them to Telegram")
    p.add_argument("--dry-run", action="store_true", help="print, do not send or save state")
    p.add_argument("--scrape-failed", action="store_true", help="the scrape step did not finish")
    p.add_argument("--run-url", help="link to the workflow run, added to failure alerts")
    p.set_defaults(func=cmd_alert)

    p = sub.add_parser("build", help="summarise data/ into site/data/ for the dashboard")
    p.add_argument("--out", default=str(ROOT / "site" / "data"))
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("schema", help="regenerate config/routes.schema.json for editors")
    p.set_defaults(func=cmd_schema)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except ConfigError as e:
        print(f"config error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
