import logging
import os
from dotenv import load_dotenv
import httpx
from app.logging_config import get_logger, log_event

load_dotenv()

logger = get_logger("ops_digest.telegram")

TELEGRAM_API_BASE = "https://api.telegram.org"


def send_telegram_message(
    text: str,
    *,
    chat_id: str | None = None,
    client: httpx.Client | None = None,
    correlation_id: str | None = None,
) -> int | None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    target_chat = (chat_id or os.getenv("TELEGRAM_CHAT_ID", "")).strip()
    if not token or not target_chat or "replace_with" in token or "replace_with" in target_chat:
        log_event(
            logger,
            logging.WARNING,
            "Telegram delivery skipped (missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID)",
            correlation_id=correlation_id,
        )
        return None

    owns_client = client is None
    http_client = client or httpx.Client(timeout=15.0)
    try:
        resp = http_client.post(
            f"{TELEGRAM_API_BASE}/bot{token}/sendMessage",
            json={"chat_id": target_chat, "text": text},
        )
        resp.raise_for_status()
        message_id = int(resp.json()["result"]["message_id"])
        log_event(
            logger,
            logging.INFO,
            "Telegram message delivered",
            correlation_id=correlation_id,
            telegram_message_id=message_id,
        )
        return message_id
    finally:
        if owns_client:
            http_client.close()
