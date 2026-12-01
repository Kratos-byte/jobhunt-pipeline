"""Personalized founder outreach generation and safe draft/SMTP/Resend delivery."""

from __future__ import annotations

import json
import logging
import os
import re
import smtplib
import urllib.request
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from .config import OutreachConfig
from .models import FounderContact, MatchResult, OutreachEmail, ResumeProfile
from .storage import PipelineStorage

logger = logging.getLogger(__name__)


def _template_outreach(
    resume: ResumeProfile,
    match: MatchResult,
    contact: FounderContact,
) -> tuple[str, str]:
    job = match.job
    first_name = (contact.name.split()[0] if contact.name else "").strip()
    greeting = f"Hi {first_name}," if first_name else f"Hi {job.company} team,"
    skills_str = ", ".join(match.matched_skills[:5]) or ", ".join(resume.skills[:5]) or "software engineering"
    post_ref = (
        f"I saw your post ({job.post_url}) about the {job.title} role at {job.company}"
        if job.post_url
        else f"I came across the {job.title} opening at {job.company}"
    )

    links = [u for u in (resume.github_url, resume.linkedin_url, resume.portfolio_url) if u]
    links_line = f"\nLinks: {' | '.join(links)}" if links else ""

    subject = f"{job.title} at {job.company} — {resume.full_name or 'Candidate'}"
    body = (
        f"{greeting}\n\n"
        f"{post_ref} and wanted to reach out directly. "
        f"My background lines up closely with what you're looking for, especially around {skills_str}.\n\n"
        f"I've already prepared my application for the role and would love to share how I can contribute quickly "
        f"to {job.company}. Happy to send over any additional work samples or jump on a quick 15-minute call.\n"
        f"{links_line}\n\n"
        f"Best,\n"
        f"{resume.full_name or 'Candidate'}\n"
        f"{resume.email}"
    ).strip()
    return subject, body


def _llm_outreach(
    resume: ResumeProfile,
    match: MatchResult,
    contact: FounderContact,
) -> tuple[str, str] | None:
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        return None

    base_url = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.environ.get("LLM_MODEL", "gpt-4o-mini")
    job = match.job

    prompt = (
        "Write a concise, genuine, high-signal cold email (under 140 words) from a candidate to a startup founder "
        "referencing their linked job post. Avoid fluff or generic hype. "
        "Return strict JSON with keys: subject, body.\n\n"
        f"FOUNDER: {contact.name or 'Founder'} ({contact.role}) at {job.company}\n"
        f"JOB TITLE: {job.title}\n"
        f"LINKED POST URL: {job.post_url or job.url}\n"
        f"POST / JOB EXCERPT:\n{(job.post_text or job.description)[:1500]}\n\n"
        f"CANDIDATE RESUME:\n{resume.raw_text[:2000]}"
    )

    payload: dict[str, Any] = {
        "model": model,
        "temperature": 0.4,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": "Respond only with valid JSON."},
            {"role": "user", "content": prompt},
        ],
    }
    req = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        parsed = json.loads(data["choices"][0]["message"]["content"])
        return str(parsed["subject"]).strip(), str(parsed["body"]).strip()
    except Exception as exc:
        logger.warning("LLM outreach generation failed, using template: %s", exc)
        return None


def _write_draft_file(outbox_dir: Path, email_obj: OutreachEmail) -> Path:
    outbox_dir.mkdir(parents=True, exist_ok=True)
    safe_company = re.sub(r"[^a-zA-Z0-9_-]+", "_", email_obj.recipient.company.lower()).strip("_")
    filename = f"{safe_company}_{email_obj.job_id}.md"
    path = outbox_dir / filename
    content = (
        f"To: {email_obj.recipient.email}\n"
        f"Recipient: {email_obj.recipient.name} ({email_obj.recipient.role})\n"
        f"Subject: {email_obj.subject}\n"
        f"Status: {email_obj.status}\n"
        f"---\n\n"
        f"{email_obj.body}\n"
    )
    path.write_text(content, encoding="utf-8")
    return path


def _send_via_resend(email_obj: OutreachEmail, sender_email: str, sender_name: str) -> None:
    api_key = os.environ.get("RESEND_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("RESEND_API_KEY is not set.")
    from_header = f"{sender_name} <{sender_email}>" if sender_name else sender_email
    payload = {
        "from": from_header,
        "to": [email_obj.recipient.email],
        "subject": email_obj.subject,
        "text": email_obj.body,
    }
    req = urllib.request.Request(
        "https://api.resend.com/emails",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        if resp.status >= 300:
            raise RuntimeError(f"Resend API returned HTTP {resp.status}")


def _send_via_smtp(
    email_obj: OutreachEmail,
    outreach_cfg: OutreachConfig,
    sender_email: str,
    sender_name: str,
    resume_path: str = "",
) -> None:
    smtp_user = os.environ.get("SMTP_USERNAME", sender_email).strip()
    smtp_pass = os.environ.get("SMTP_PASSWORD", "").strip()
    if not smtp_user or not smtp_pass:
        raise RuntimeError("SMTP_USERNAME and SMTP_PASSWORD must be set to send via SMTP.")

    msg = EmailMessage()
    msg["From"] = f"{sender_name} <{sender_email}>" if sender_name else sender_email
    msg["To"] = email_obj.recipient.email
    msg["Subject"] = email_obj.subject
    msg.set_content(email_obj.body)

    if resume_path and Path(resume_path).exists() and Path(resume_path).suffix.lower() == ".pdf":
        pdf_bytes = Path(resume_path).read_bytes()
        msg.add_attachment(
            pdf_bytes,
            maintype="application",
            subtype="pdf",
            filename=Path(resume_path).name,
        )

    with smtplib.SMTP(outreach_cfg.smtp_host, outreach_cfg.smtp_port, timeout=20) as server:
        server.starttls()
        server.login(smtp_user, smtp_pass)
        server.send_message(msg)


def process_founder_outreach(
    resume: ResumeProfile,
    match: MatchResult,
    contact: FounderContact,
    outreach_cfg: OutreachConfig,
    storage: PipelineStorage,
    dry_run: bool = False,
    use_llm: bool = True,
) -> OutreachEmail:
    """Draft or send a founder email with strict deduplication and daily rate limits."""
    if storage.has_contacted_email(contact.email):
        return OutreachEmail(
            recipient=contact,
            job_id=match.job.job_id,
            subject="",
            body="",
            status="skipped",
            error="Recipient already contacted.",
        )

    if storage.count_company_outreach(contact.company) >= outreach_cfg.max_emails_per_company:
        return OutreachEmail(
            recipient=contact,
            job_id=match.job.job_id,
            subject="",
            body="",
            status="skipped",
            error="Company outreach cap reached.",
        )

    generated = _llm_outreach(resume, match, contact) if use_llm else None
    subject, body = generated if generated else _template_outreach(resume, match, contact)
    email_obj = OutreachEmail(
        recipient=contact,
        job_id=match.job.job_id,
        subject=subject,
        body=body,
        status="draft",
    )

    if dry_run or outreach_cfg.mode != "send":
        _write_draft_file(Path(outreach_cfg.outbox_dir), email_obj)
        storage.save_outreach(email_obj)
        return email_obj

    if storage.count_emails_sent_today() >= outreach_cfg.daily_email_limit:
        email_obj.status = "draft"
        email_obj.error = "Daily email limit reached; saved as draft."
        _write_draft_file(Path(outreach_cfg.outbox_dir), email_obj)
        storage.save_outreach(email_obj)
        return email_obj

    sender_email = outreach_cfg.sender_email or os.environ.get("SENDER_EMAIL") or resume.email
    sender_name = outreach_cfg.sender_name or resume.full_name

    try:
        if os.environ.get("RESEND_API_KEY"):
            _send_via_resend(email_obj, sender_email, sender_name)
        else:
            _send_via_smtp(email_obj, outreach_cfg, sender_email, sender_name, resume.source_path)
        email_obj.status = "sent"
    except Exception as exc:
        logger.error("Failed to send email to %s: %s", contact.email, exc)
        email_obj.status = "failed"
        email_obj.error = str(exc)
        _write_draft_file(Path(outreach_cfg.outbox_dir), email_obj)

    storage.save_outreach(email_obj)
    return email_obj
