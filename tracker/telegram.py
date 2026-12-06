"""Send a message through the Telegram Bot API."""

from __future__ import annotations

import os

import httpx

API = "https://api.telegram.org"
MAX_LEN = 4096


class TelegramError(Exception):
    pass


def credentials() -> tuple[str, str] | None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    return (token, chat) if token and chat else None


def send(text: str, token: str, chat_id: str, client: httpx.Client | None = None) -> None:
    if len(text) > MAX_LEN:
        text = text[: MAX_LEN - 1] + "…"
    own = client is None
    client = client or httpx.Client(timeout=20)
    try:
        r = client.post(
            f"{API}/bot{token}/sendMessage",
            data={
                "chat_id": chat_id,
                "text": text,
                "parse_mode": "HTML",
                "disable_web_page_preview": "true",
            },
        )
    except httpx.HTTPError as e:
        raise TelegramError(f"cannot reach Telegram: {type(e).__name__}") from e
    finally:
        if own:
            client.close()
    if r.status_code != 200 or not r.json().get("ok"):
        # never echo the URL: it contains the bot token
        raise TelegramError(f"Telegram rejected the message: HTTP {r.status_code} {r.text[:200]}")
