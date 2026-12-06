"""Pydantic schema for config/routes.yaml."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

WEEKDAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]
IATA_PATTERN = r"^[A-Z]{3}$"
AIRPORTS_PATTERN = r"^[A-Z]{3}(/[A-Z]{3})*$"  # one or more, e.g. "BKK/DMK"
KEY_PATTERN = r"^[a-z0-9][a-z0-9_-]*$"

Seat = Literal["economy", "premium-economy", "business", "first"]


class ConfigError(Exception):
    """routes.yaml is missing or invalid."""


class SearchDefaults(BaseModel):
    model_config = ConfigDict(extra="forbid")

    currency: str = Field(default="THB", pattern=r"^[A-Z]{3}$")
    language: str = "en"
    adults: int = Field(default=1, ge=1, le=9)
    seat: Seat = "economy"
    max_stops: int | None = Field(default=None, ge=0)
    max_duration_h: float | None = Field(default=None, gt=0)
    keep_top_n: int = Field(default=10, ge=1, le=50)
    # cheapest flights per search kept for good in data/flights (airline / airport comparisons)
    history_top_n: int = Field(default=5, ge=1, le=50)


class AlertConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_price: int | None = Field(default=None, gt=0)
    notify_new_low: bool = True
    min_drop_pct: float = Field(default=0, ge=0, lt=100)


class Route(SearchDefaults):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    key: str = Field(pattern=KEY_PATTERN)
    name: str
    enabled: bool = True
    # One airport ("BKK") or several searched together ([BKK, DMK] -> "BKK/DMK").
    origin: str = Field(alias="from", pattern=AIRPORTS_PATTERN)
    destination: str = Field(alias="to", pattern=AIRPORTS_PATTERN)
    depart_from: dt.date
    depart_to: dt.date
    weekdays: list[str] = Field(default_factory=list)
    exclude_airlines: list[str] = Field(default_factory=list)
    alert: AlertConfig = Field(default_factory=AlertConfig)

    @field_validator("origin", "destination", mode="before")
    @classmethod
    def _join_airports(cls, value: Any) -> Any:
        if isinstance(value, list):
            return "/".join(str(v).strip() for v in value)
        return value

    @field_validator("weekdays")
    @classmethod
    def _check_weekdays(cls, value: list[str]) -> list[str]:
        upper = [d.upper() for d in value]
        bad = [d for d in upper if d not in WEEKDAYS]
        if bad:
            raise ValueError(f"unknown weekday(s) {bad}; use {WEEKDAYS}")
        return upper

    @model_validator(mode="after")
    def _check_range(self) -> Route:
        if self.depart_to < self.depart_from:
            raise ValueError(f"depart_to {self.depart_to} is before depart_from {self.depart_from}")
        return self

    @property
    def search_key(self) -> str:
        """What was searched, written on every stored row.

        Rows are compared only with rows of the same search_key, so changing the
        airports or filters starts a new series instead of deleting old data.
        Example: "BKK/DMK>KIX|stops:0|economy|adults:1|THB".
        """
        stops = "any" if self.max_stops is None else str(self.max_stops)
        parts = [
            f"{self.origin}>{self.destination}",
            f"stops:{stops}",
            self.seat,
            f"adults:{self.adults}",
            self.currency,
        ]
        if self.max_duration_h is not None:
            parts.append(f"max_h:{self.max_duration_h:g}")
        if self.exclude_airlines:
            parts.append("exclude:" + ",".join(sorted(a.upper() for a in self.exclude_airlines)))
        return "|".join(parts)

    def depart_dates(self, today: dt.date) -> list[dt.date]:
        """Departure dates still worth searching: from today on, matching weekdays."""
        start = max(self.depart_from, today)
        allowed = {WEEKDAYS.index(d) for d in self.weekdays}
        dates = []
        day = start
        while day <= self.depart_to:
            if not allowed or day.weekday() in allowed:
                dates.append(day)
            day += dt.timedelta(days=1)
        return dates


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid")

    defaults: SearchDefaults = Field(default_factory=SearchDefaults)
    routes: list[Route]

    @model_validator(mode="before")
    @classmethod
    def _apply_defaults(cls, data: Any) -> Any:
        """Each route inherits `defaults`; values set on the route win."""
        if not isinstance(data, dict):
            return data
        defaults = data.get("defaults") or {}
        routes = data.get("routes") or []
        if not isinstance(defaults, dict) or not isinstance(routes, list):
            return data
        merged = [{**defaults, **r} if isinstance(r, dict) else r for r in routes]
        return {**data, "routes": merged}

    @model_validator(mode="after")
    def _unique_keys(self) -> Config:
        seen: set[str] = set()
        for route in self.routes:
            if route.key in seen:
                raise ValueError(f"duplicate route key {route.key!r}")
            seen.add(route.key)
        return self

    def route(self, key: str) -> Route:
        for r in self.routes:
            if r.key == key:
                return r
        raise ConfigError(f"route {key!r} not found; known: {[r.key for r in self.routes]}")


def load_config(path: Path) -> Config:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError as e:
        raise ConfigError(f"config file not found: {path}") from e
    except yaml.YAMLError as e:
        raise ConfigError(f"{path} is not valid YAML: {e}") from e
    try:
        return Config.model_validate(raw)
    except ValidationError as e:
        raise ConfigError(f"{path} is invalid:\n{e}") from e


def json_schema() -> dict[str, Any]:
    """JSON Schema for editors (config/routes.schema.json)."""
    schema = Config.model_json_schema(by_alias=True)
    schema["title"] = "Flight Price Tracker routes"
    # `from`/`to` also accept a list of airports ([BKK, DMK]); see _join_airports
    props = schema["$defs"]["Route"]["properties"]
    for name in ("from", "to"):
        single = props[name]
        props[name] = {
            "title": single.get("title", name),
            "anyOf": [
                {"type": "string", "pattern": AIRPORTS_PATTERN},
                {"type": "array", "items": {"type": "string", "pattern": IATA_PATTERN}},
            ],
        }
    return schema
