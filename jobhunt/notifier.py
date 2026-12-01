"""Digest notifications to Discord, Slack, or Telegram after each pipeline cycle."""

from __future__ import annotations

import json
import logging
import os
import urllib.request
from typing import Any

logger = logging.getLogger(__name__)


def format_run_digest(summary: dict[str, Any]) -> str:
    lines = [
        "**Job Hunt Pipeline Run Summary**",
        f"- New jobs discovered: {summary.get('discovered', 0)}",
        f"- Matched roles: {summary.get('matched', 0)}",
        f"- Application packets ready: {summary.get('applications_prepared', 0)}",
        f"- Founder emails drafted: {summary.get('emails_drafted', 0)}",
        f"- Founder emails sent: {summary.get('emails_sent', 0)}",
    ]
    top_matches = summary.get("top_matches", [])
    if top_matches:
        lines.append("\nTop Matches:")
        for item in top_matches[:5]:
            lines.append(f"• [{item['score']}] {item['company']} — {item['title']} ({item['apply_url']})")
    return "\n".join(lines)


def send_notifications(summary: dict[str, Any], dry_run: bool = False) -> None:
    if dry_run:
        return

    message = format_run_digest(summary)

    webhook_url = os.environ.get("NOTIFY_WEBHOOK_URL", "").strip()
    if webhook_url:
        payload = {"content": message, "text": message}
        req = urllib.request.Request(
            webhook_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=10):
                pass
        except Exception as exc:
            logger.warning("Webhook notification failed: %s", exc)

    tg_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    tg_chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if tg_token and tg_chat_id:
        payload = {"chat_id": tg_chat_id, "text": message}
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{tg_token}/sendMessage",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=10):
                pass
        except Exception as exc:
            logger.warning("Telegram notification failed: %s", exc)
