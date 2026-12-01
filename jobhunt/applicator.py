"""Tailored job application packet generator and official ATS API submitter."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from .config import ApplicationConfig
from .models import ApplicationRecord, MatchResult, ResumeProfile
from .storage import PipelineStorage

logger = logging.getLogger(__name__)


def _build_cover_note(resume: ResumeProfile, match: MatchResult) -> str:
    job = match.job
    skills_str = ", ".join(match.matched_skills[:6]) or ", ".join(resume.skills[:6]) or "software development"
    return (
        f"Dear {job.company} Hiring Team,\n\n"
        f"I am excited to apply for the {job.title} position at {job.company}. "
        f"Based on my experience with {skills_str}, I believe I can contribute immediately to your team.\n\n"
        f"Match highlights: {match.rationale}\n\n"
        f"Thank you for your time and consideration.\n"
        f"Best regards,\n"
        f"{resume.full_name or 'Candidate'}\n"
        f"{resume.email} | {resume.linkedin_url or resume.github_url}"
    ).strip()


def prepare_or_submit_application(
    resume: ResumeProfile,
    match: MatchResult,
    app_cfg: ApplicationConfig,
    storage: PipelineStorage,
    dry_run: bool = False,
) -> ApplicationRecord:
    """Create a complete application packet; flag CAPTCHA/login-gated forms for manual review."""
    job = match.job
    if storage.has_applied(job.job_id):
        return ApplicationRecord(
            job_id=job.job_id,
            company=job.company,
            title=job.title,
            apply_url=job.apply_url or job.url,
            status="already_processed",
            notes="Job already has an application record.",
        )

    if storage.count_applications_today() >= app_cfg.daily_application_limit:
        return ApplicationRecord(
            job_id=job.job_id,
            company=job.company,
            title=job.title,
            apply_url=job.apply_url or job.url,
            status="manual_review_required",
            notes="Daily application quota reached; queued for next cycle.",
        )

    cover_note = _build_cover_note(resume, match)
    packets_dir = Path(app_cfg.packets_dir)
    packets_dir.mkdir(parents=True, exist_ok=True)
    safe_name = re.sub(r"[^a-zA-Z0-9_-]+", "_", f"{job.company}_{job.title}").strip("_")[:60]
    packet_path = packets_dir / f"{safe_name}_{job.job_id}.json"

    packet_data = {
        "job_id": job.job_id,
        "source": job.source,
        "company": job.company,
        "title": job.title,
        "location": job.location,
        "apply_url": job.apply_url or job.url,
        "post_url": job.post_url,
        "match_score": match.score,
        "matched_skills": match.matched_skills,
        "rationale": match.rationale,
        "candidate": {
            "full_name": resume.full_name,
            "email": resume.email,
            "phone": resume.phone,
            "linkedin_url": resume.linkedin_url,
            "github_url": resume.github_url,
            "portfolio_url": resume.portfolio_url,
            "resume_path": resume.source_path,
        },
        "cover_note": cover_note,
    }
    packet_path.write_text(json.dumps(packet_data, indent=2), encoding="utf-8")

    # Never attempt to bypass CAPTCHAs or login walls on third-party ATS portals.
    # Packet mode prepares everything for 1-click submission; official API submission
    # requires explicit per-ATS API keys configured by the employer/candidate.
    status = "packet_ready"
    notes = "Application packet generated with tailored cover note and direct apply URL."
    if app_cfg.mode == "auto_api" and not dry_run:
        status = "manual_review_required"
        notes = (
            "Direct unauthenticated ATS submission is gated by anti-bot/CAPTCHA checks on most boards. "
            "Packet saved for quick review and submission via apply_url."
        )

    record = ApplicationRecord(
        job_id=job.job_id,
        company=job.company,
        title=job.title,
        apply_url=job.apply_url or job.url,
        status=status,
        packet_path=str(packet_path),
        cover_note=cover_note,
        notes=notes,
    )
    storage.save_application(record)
    return record
