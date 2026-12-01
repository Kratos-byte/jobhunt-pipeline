"""Founder and hiring-contact discovery from linked posts and optional enrichment APIs."""

from __future__ import annotations

import json
import logging
import os
import urllib.parse
import urllib.request

from .config import OutreachConfig
from .models import FounderContact, JobPosting

logger = logging.getLogger(__name__)

FOUNDER_TITLES = ("founder", "co-founder", "cofounder", "ceo", "cto", "head of engineering")


def _hunter_domain_search(company: str, domain: str) -> list[FounderContact]:
    api_key = os.environ.get("HUNTER_API_KEY", "").strip()
    if not api_key or not domain:
        return []

    url = (
        "https://api.hunter.io/v2/domain-search?"
        + urllib.parse.urlencode({"domain": domain, "api_key": api_key, "limit": 10})
    )
    try:
        with urllib.request.urlopen(url, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        logger.warning("Hunter.io lookup failed for %s: %s", domain, exc)
        return []

    contacts: list[FounderContact] = []
    for person in (data.get("data") or {}).get("emails", []):
        position = (person.get("position") or "").lower()
        email = person.get("value") or ""
        if not email:
            continue
        if any(t in position for t in FOUNDER_TITLES):
            full_name = f"{person.get('first_name') or ''} {person.get('last_name') or ''}".strip()
            contacts.append(
                FounderContact(
                    company=company,
                    domain=domain,
                    email=email,
                    name=full_name,
                    role=person.get("position") or "Founder",
                    source="hunter",
                    confidence=float(person.get("confidence") or 75.0) / 100.0,
                )
            )
    return contacts


def _apollo_founder_search(company: str, domain: str) -> list[FounderContact]:
    api_key = os.environ.get("APOLLO_API_KEY", "").strip()
    if not api_key or not domain:
        return []

    payload = {
        "q_organization_domains": domain,
        "person_titles": ["founder", "co-founder", "ceo", "cto"],
        "page": 1,
        "per_page": 5,
    }
    req = urllib.request.Request(
        "https://api.apollo.io/v1/mixed_people/search",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "X-Api-Key": api_key,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        logger.warning("Apollo lookup failed for %s: %s", domain, exc)
        return []

    contacts: list[FounderContact] = []
    for person in data.get("people", []):
        email = person.get("email") or ""
        if not email or "email_not_unlocked" in email:
            continue
        contacts.append(
            FounderContact(
                company=company,
                domain=domain,
                email=email,
                name=person.get("name") or "",
                role=person.get("title") or "Founder",
                source="apollo",
                confidence=0.85,
            )
        )
    return contacts


def find_founders_for_job(
    job: JobPosting,
    outreach_cfg: OutreachConfig,
    allow_network: bool = True,
) -> list[FounderContact]:
    """Resolve founder/hiring contacts from linked post emails + enrichment APIs."""
    suppressed = {d.lower() for d in outreach_cfg.suppression_domains}
    contacts: list[FounderContact] = []
    seen_emails: set[str] = set()

    # 1. Direct emails mentioned in the linked job post or job description
    for email in job.contact_emails:
        email_l = email.lower()
        domain = email_l.split("@", 1)[-1]
        if domain in suppressed or email_l in seen_emails:
            continue
        seen_emails.add(email_l)
        contacts.append(
            FounderContact(
                company=job.company,
                domain=job.company_domain or domain,
                email=email,
                name=job.post_author or "",
                role="Founder / Hiring Lead",
                source="post_text",
                confidence=0.95,
            )
        )

    # 2. Optional enrichment via Hunter.io / Apollo.io when API keys are configured
    if allow_network and job.company_domain and job.company_domain.lower() not in suppressed:
        for enriched in _hunter_domain_search(job.company, job.company_domain) + _apollo_founder_search(
            job.company, job.company_domain
        ):
            email_l = enriched.email.lower()
            if email_l not in seen_emails:
                seen_emails.add(email_l)
                contacts.append(enriched)

    contacts.sort(key=lambda c: c.confidence, reverse=True)
    return contacts
