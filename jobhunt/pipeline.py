"""End-to-end job hunting and founder outreach pipeline orchestrator."""

from __future__ import annotations

import logging
import time
from typing import Any

from .applicator import prepare_or_submit_application
from .config import PipelineConfig
from .founder_finder import find_founders_for_job
from .matcher import score_job
from .notifier import send_notifications
from .outreach import process_founder_outreach
from .resume_parser import parse_resume
from .sources import discover_all_jobs
from .storage import PipelineStorage

logger = logging.getLogger(__name__)


def run_once(
    config: PipelineConfig,
    dry_run: bool = False,
    offline: bool = False,
    use_llm: bool = True,
) -> dict[str, Any]:
    """Execute one full discovery -> match -> apply -> founder-outreach cycle."""
    storage = PipelineStorage(config.db_path)
    try:
        resume = parse_resume(config.candidate)
        jobs = discover_all_jobs(config.sources, storage=storage, offline=offline)

        discovered_new = 0
        matched_count = 0
        apps_prepared = 0
        emails_drafted = 0
        emails_sent = 0
        top_matches: list[dict[str, Any]] = []

        for job in jobs:
            if storage.job_exists(job.job_id):
                continue
            discovered_new += 1

            match = score_job(
                resume=resume,
                job=job,
                candidate_cfg=config.candidate,
                use_llm=use_llm and not offline,
            )
            storage.save_job_match(match)

            if job.post_url:
                storage.mark_linked_post_processed(job.post_url)

            if not match.recommended:
                continue

            matched_count += 1
            top_matches.append(
                {
                    "job_id": job.job_id,
                    "company": job.company,
                    "title": job.title,
                    "score": match.score,
                    "apply_url": job.apply_url or job.url,
                    "matched_skills": match.matched_skills,
                }
            )

            app_record = prepare_or_submit_application(
                resume=resume,
                match=match,
                app_cfg=config.application,
                storage=storage,
                dry_run=dry_run,
            )
            if app_record.status in {"packet_ready", "submitted", "manual_review_required"}:
                apps_prepared += 1

            founders = find_founders_for_job(
                job=job,
                outreach_cfg=config.outreach,
                allow_network=not offline,
            )
            for contact in founders[: config.outreach.max_emails_per_company]:
                outreach = process_founder_outreach(
                    resume=resume,
                    match=match,
                    contact=contact,
                    outreach_cfg=config.outreach,
                    storage=storage,
                    dry_run=dry_run,
                    use_llm=use_llm and not offline,
                )
                if outreach.status == "sent":
                    emails_sent += 1
                elif outreach.status == "draft":
                    emails_drafted += 1

        top_matches.sort(key=lambda item: item["score"], reverse=True)
        summary = {
            "discovered": discovered_new,
            "matched": matched_count,
            "applications_prepared": apps_prepared,
            "emails_drafted": emails_drafted,
            "emails_sent": emails_sent,
            "top_matches": top_matches[:10],
            "totals": storage.get_summary_stats(),
        }
        send_notifications(summary, dry_run=dry_run or offline)
        return summary
    finally:
        storage.close()


def run_daemon(
    config: PipelineConfig,
    dry_run: bool = False,
    offline: bool = False,
    use_llm: bool = True,
) -> None:
    """Run the pipeline continuously on a fixed interval for 24/7 Docker/VPS hosting."""
    interval_seconds = max(60, config.interval_minutes * 60)
    logger.info("Starting 24/7 job-hunt daemon (interval: %d minutes)", config.interval_minutes)
    while True:
        try:
            summary = run_once(config, dry_run=dry_run, offline=offline, use_llm=use_llm)
            logger.info("Cycle complete: %s", summary)
        except Exception as exc:
            logger.exception("Pipeline cycle failed: %s", exc)
        time.sleep(interval_seconds)
