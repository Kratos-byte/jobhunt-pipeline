"""Core data models for the job hunting and founder outreach pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class ResumeProfile:
    raw_text: str
    full_name: str = ""
    email: str = ""
    phone: str = ""
    linkedin_url: str = ""
    github_url: str = ""
    portfolio_url: str = ""
    skills: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    summary: str = ""
    source_path: str = ""


@dataclass
class JobPosting:
    job_id: str
    source: str  # greenhouse | lever | ashby | remotive | rss | linked_post
    company: str
    title: str
    url: str
    location: str = ""
    description: str = ""
    apply_url: str = ""
    company_domain: str = ""
    post_url: str = ""  # Original linked post URL (e.g. LinkedIn/X/blog post)
    post_author: str = ""
    post_text: str = ""
    contact_emails: list[str] = field(default_factory=list)
    discovered_at: str = field(default_factory=utc_now_iso)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class MatchResult:
    job: JobPosting
    score: float  # 0.0 - 100.0
    matched_skills: list[str] = field(default_factory=list)
    missing_skills: list[str] = field(default_factory=list)
    rationale: str = ""
    is_internship: bool = False
    recommended: bool = False


@dataclass
class FounderContact:
    company: str
    domain: str
    email: str
    name: str = ""
    role: str = "Founder"
    source: str = "post_text"  # post_text | hunter | apollo | manual
    confidence: float = 0.0


@dataclass
class OutreachEmail:
    recipient: FounderContact
    job_id: str
    subject: str
    body: str
    status: str = "draft"  # draft | sent | skipped | failed
    error: str = ""
    created_at: str = field(default_factory=utc_now_iso)


@dataclass
class ApplicationRecord:
    job_id: str
    company: str
    title: str
    apply_url: str
    status: str  # packet_ready | submitted | manual_review_required | failed
    packet_path: str = ""
    cover_note: str = ""
    notes: str = ""
    updated_at: str = field(default_factory=utc_now_iso)
