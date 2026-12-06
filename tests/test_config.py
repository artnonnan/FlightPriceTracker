import datetime as dt
from pathlib import Path

import pytest

from tracker.config import ConfigError, load_config

ROOT = Path(__file__).resolve().parent.parent


def write(tmp_path, text):
    p = tmp_path / "routes.yaml"
    p.write_text(text, encoding="utf-8")
    return p


BASE = """
defaults: {currency: THB, adults: 1, max_stops: 1}
routes:
  - key: cnx-fuk
    name: x
    from: CNX
    to: FUK
    depart_from: 2027-01-01
    depart_to: 2027-01-10
"""


def test_repo_config_is_valid():
    cfg = load_config(ROOT / "config" / "routes.yaml")
    assert any(r.enabled for r in cfg.routes)


def test_defaults_merge_and_route_override(tmp_path):
    cfg = load_config(write(tmp_path, BASE + "    max_stops: 0\n"))
    r = cfg.routes[0]
    assert (r.currency, r.adults, r.max_stops) == ("THB", 1, 0)
    assert (r.origin, r.destination) == ("CNX", "FUK")


def test_past_dates_dropped_and_weekdays(tmp_path):
    cfg = load_config(write(tmp_path, BASE + "    weekdays: [fri, SAT]\n"))
    r = cfg.routes[0]
    assert r.depart_dates(dt.date(2026, 12, 6))[0] == dt.date(2027, 1, 1)  # Fri
    assert r.depart_dates(dt.date(2026, 12, 6)) == [
        dt.date(2027, 1, 1),
        dt.date(2027, 1, 2),
        dt.date(2027, 1, 8),
        dt.date(2027, 1, 9),
    ]
    assert r.depart_dates(dt.date(2027, 1, 9)) == [dt.date(2027, 1, 9)]
    assert r.depart_dates(dt.date(2027, 2, 1)) == []


@pytest.mark.parametrize(
    "patch, message",
    [
        (("from: CNX", "from: cnx"), "routes.0.from"),
        (("to: FUK", "to: FUKU"), "routes.0.to"),
        (("depart_to: 2027-01-10", "depart_to: 2026-12-01"), "before depart_from"),
        (("key: cnx-fuk", "key: CNX FUK"), "key"),
    ],
)
def test_invalid_config_fails_clearly(tmp_path, patch, message):
    with pytest.raises(ConfigError, match=message):
        load_config(write(tmp_path, BASE.replace(*patch)))


def test_duplicate_keys(tmp_path):
    text = BASE + BASE.split("routes:\n", 1)[1]
    with pytest.raises(ConfigError, match="duplicate"):
        load_config(write(tmp_path, text))


def test_bad_weekday(tmp_path):
    with pytest.raises(ConfigError, match="weekday"):
        load_config(write(tmp_path, BASE + "    weekdays: [FRIDAY]\n"))


def test_schema_file_is_current():
    import json

    from tracker.config import json_schema

    on_disk = json.loads((ROOT / "config" / "routes.schema.json").read_text("utf-8"))
    assert on_disk == json_schema(), "run: uv run python -m tracker schema"


def test_several_airports(tmp_path):
    cfg = load_config(write(tmp_path, BASE.replace("from: CNX", "from: [BKK, DMK]")))
    assert cfg.routes[0].origin == "BKK/DMK"
    cfg = load_config(write(tmp_path, BASE.replace("from: CNX", "from: BKK/DMK")))
    assert cfg.routes[0].origin == "BKK/DMK"
    with pytest.raises(ConfigError, match="routes.0.from"):
        load_config(write(tmp_path, BASE.replace("from: CNX", "from: [BKK, dmk]")))


def test_search_key_names_what_was_searched(tmp_path):
    text = BASE.replace("from: CNX", "from: [BKK, DMK]") + "    max_stops: 0\n"
    cfg = load_config(write(tmp_path, text))
    assert cfg.routes[0].search_key == "BKK/DMK>FUK|stops:0|economy|adults:1|THB"
    text += "    exclude_airlines: [vz, FD]\n    max_duration_h: 8\n"
    key = load_config(write(tmp_path, text)).routes[0].search_key
    assert key.endswith("|max_h:8|exclude:FD,VZ")
