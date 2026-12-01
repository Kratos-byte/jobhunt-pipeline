"""SQLite persistence layer for deduplication, quota tracking, and audit logs."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .models import ApplicationRecord, JobPosting, MatchResult, OutreachEmail


class PipelineStorage:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path))
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def close(self) -> None:
        self._conn.close()

    def _init_schema(self) -> None:
        cur = self._conn.cursor()
        cur.executescript(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                job_id TEXT PRIMARY KEY,
                source TEXT NOT NULL,
                company TEXT NOT NULL,
                title TEXT NOT NULL,
                url TEXT NOT NULL,
                apply_url TEXT,
                location TEXT,
                company_domain TEXT,
                post_url TEXT,
                match_score REAL,
                recommended INTEGER DEFAULT 0,
                rationale TEXT,
                discovered_at TEXT NOT NULL,
                metadata_json TEXT
            );

            CREATE TABLE IF NOT EXISTS applications (
                job_id TEXT PRIMARY KEY,
                company TEXT NOT NULL,
                title TEXT NOT NULL,
                apply_url TEXT,
                status TEXT NOT NULL,
                packet_path TEXT,
                notes TEXT,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS outreach_emails (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id TEXT NOT NULL,
                company TEXT NOT NULL,
                domain TEXT,
                recipient_email TEXT NOT NULL,
                recipient_name TEXT,
                subject TEXT NOT NULL,
                body TEXT NOT NULL,
                status TEXT NOT NULL,
                error TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS linked_posts_queue (
                url TEXT PRIMARY KEY,
                company TEXT,
                title TEXT,
                post_text TEXT,
                apply_url TEXT,
                added_at TEXT NOT NULL,
                processed INTEGER DEFAULT 0
            );
            """
        )
        self._conn.commit()

    def job_exists(self, job_id: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM jobs WHERE job_id = ?", (job_id,)
        ).fetchone()
        return row is not None

    def save_job_match(self, match: MatchResult) -> None:
        job = match.job
        self._conn.execute(
            """
            INSERT OR REPLACE INTO jobs (
                job_id, source, company, title, url, apply_url, location,
                company_domain, post_url, match_score, recommended, rationale,
                discovered_at, metadata_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                job.job_id,
                job.source,
                job.company,
                job.title,
                job.url,
                job.apply_url,
                job.location,
                job.company_domain,
                job.post_url,
                match.score,
                1 if match.recommended else 0,
                match.rationale,
                job.discovered_at,
                json.dumps(job.metadata),
            ),
        )
        self._conn.commit()

    def save_application(self, record: ApplicationRecord) -> None:
        self._conn.execute(
            """
            INSERT OR REPLACE INTO applications (
                job_id, company, title, apply_url, status, packet_path, notes, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record.job_id,
                record.company,
                record.title,
                record.apply_url,
                record.status,
                record.packet_path,
                record.notes,
                record.updated_at,
            ),
        )
        self._conn.commit()

    def has_applied(self, job_id: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM applications WHERE job_id = ?", (job_id,)
        ).fetchone()
        return row is not None

    def count_applications_today(self) -> int:
        today_prefix = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        row = self._conn.execute(
            "SELECT COUNT(*) AS cnt FROM applications WHERE updated_at LIKE ? AND status IN ('submitted', 'packet_ready')",
            (f"{today_prefix}%",),
        ).fetchone()
        return int(row["cnt"]) if row else 0

    def has_contacted_email(self, email: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM outreach_emails WHERE LOWER(recipient_email) = LOWER(?) AND status IN ('sent', 'draft')",
            (email,),
        ).fetchone()
        return row is not None

    def count_company_outreach(self, company: str) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) AS cnt FROM outreach_emails WHERE LOWER(company) = LOWER(?) AND status IN ('sent', 'draft')",
            (company,),
        ).fetchone()
        return int(row["cnt"]) if row else 0

    def count_emails_sent_today(self) -> int:
        today_prefix = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        row = self._conn.execute(
            "SELECT COUNT(*) AS cnt FROM outreach_emails WHERE created_at LIKE ? AND status = 'sent'",
            (f"{today_prefix}%",),
        ).fetchone()
        return int(row["cnt"]) if row else 0

    def save_outreach(self, email_obj: OutreachEmail) -> None:
        self._conn.execute(
            """
            INSERT INTO outreach_emails (
                job_id, company, domain, recipient_email, recipient_name,
                subject, body, status, error, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                email_obj.job_id,
                email_obj.recipient.company,
                email_obj.recipient.domain,
                email_obj.recipient.email,
                email_obj.recipient.name,
                email_obj.subject,
                email_obj.body,
                email_obj.status,
                email_obj.error,
                email_obj.created_at,
            ),
        )
        self._conn.commit()

    def enqueue_linked_post(
        self,
        url: str,
        company: str = "",
        title: str = "",
        post_text: str = "",
        apply_url: str = "",
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        self._conn.execute(
            """
            INSERT OR REPLACE INTO linked_posts_queue (
                url, company, title, post_text, apply_url, added_at, processed
            ) VALUES (?, ?, ?, ?, ?, ?, 0)
            """,
            (url, company, title, post_text, apply_url, now),
        )
        self._conn.commit()

    def get_pending_linked_posts(self) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM linked_posts_queue WHERE processed = 0 ORDER BY added_at ASC"
        ).fetchall()
        return [dict(row) for row in rows]

    def mark_linked_post_processed(self, url: str) -> None:
        self._conn.execute(
            "UPDATE linked_posts_queue SET processed = 1 WHERE url = ?", (url,)
        )
        self._conn.commit()

    def get_summary_stats(self) -> dict[str, Any]:
        jobs_total = self._conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        jobs_recommended = self._conn.execute(
            "SELECT COUNT(*) FROM jobs WHERE recommended = 1"
        ).fetchone()[0]
        apps_total = self._conn.execute("SELECT COUNT(*) FROM applications").fetchone()[0]
        apps_submitted = self._conn.execute(
            "SELECT COUNT(*) FROM applications WHERE status = 'submitted'"
        ).fetchone()[0]
        emails_draft = self._conn.execute(
            "SELECT COUNT(*) FROM outreach_emails WHERE status = 'draft'"
        ).fetchone()[0]
        emails_sent = self._conn.execute(
            "SELECT COUNT(*) FROM outreach_emails WHERE status = 'sent'"
        ).fetchone()[0]
        return {
            "jobs_seen": jobs_total,
            "jobs_matched": jobs_recommended,
            "applications_total": apps_total,
            "applications_submitted": apps_submitted,
            "founder_emails_drafted": emails_draft,
            "founder_emails_sent": emails_sent,
        }
