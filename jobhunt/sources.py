"""Job and linked-post discovery sources (public ATS APIs, RSS, and linked posts)."""

from __future__ import annotations

import hashlib
import html
import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from .config import SourcesConfig
from .models import JobPosting
from .storage import PipelineStorage

logger = logging.getLogger(__name__)

USER_AGENT = "JobHuntPipeline/1.0 (+https://github.com/job-hunt-pipeline)"
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
URL_RE = re.compile(r"https?://[^\s<>'\"()]+")
TAG_RE = re.compile(r"<[^>]+>")

IGNORED_EMAIL_DOMAINS = {
    "example.com",
    "linkedin.com",
    "greenhouse.io",
    "lever.co",
    "ashbyhq.com",
    "sentry.io",
    "w3.org",
}


def _strip_html(raw: str) -> str:
    text = TAG_RE.sub(" ", raw or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _make_job_id(source: str, key: str) -> str:
    digest = hashlib.sha256(f"{source}:{key}".encode("utf-8")).hexdigest()[:16]
    return f"{source}_{digest}"


def _extract_domain(url: str) -> str:
    if not url:
        return ""
    host = urllib.parse.urlparse(url).netloc.lower()
    host = host.removeprefix("www.")
    if host in {"boards.greenhouse.io", "jobs.lever.co", "jobs.ashbyhq.com", "linkedin.com", "remotive.com"}:
        return ""
    return host


def _extract_emails(text: str) -> list[str]:
    found = []
    for email in EMAIL_RE.findall(text or ""):
        domain = email.split("@", 1)[-1].lower()
        if domain not in IGNORED_EMAIL_DOMAINS and not email.lower().startswith("noreply"):
            found.append(email)
    return sorted(set(found))


def _http_get_text(url: str, timeout: int = 15) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _http_get_json(url: str, timeout: int = 15) -> Any:
    return json.loads(_http_get_text(url, timeout=timeout))


def fetch_greenhouse_jobs(board_token: str, limit: int = 25) -> list[JobPosting]:
    url = f"https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs?content=true"
    try:
        data = _http_get_json(url)
    except Exception as exc:
        logger.warning("Greenhouse fetch failed for %s: %s", board_token, exc)
        return []

    postings: list[JobPosting] = []
    for item in data.get("jobs", [])[:limit]:
        desc = _strip_html(item.get("content", ""))
        job_url = item.get("absolute_url", "")
        loc = (item.get("location") or {}).get("name", "")
        postings.append(
            JobPosting(
                job_id=_make_job_id("greenhouse", f"{board_token}:{item.get('id')}"),
                source="greenhouse",
                company=board_token,
                title=item.get("title", "Untitled Role"),
                url=job_url,
                apply_url=job_url,
                location=loc,
                description=desc,
                company_domain=f"{board_token}.com",
                contact_emails=_extract_emails(desc),
                metadata={"board_token": board_token, "ats_job_id": str(item.get("id", ""))},
            )
        )
    return postings


def fetch_lever_jobs(site: str, limit: int = 25) -> list[JobPosting]:
    url = f"https://api.lever.co/v0/postings/{site}?mode=json"
    try:
        data = _http_get_json(url)
    except Exception as exc:
        logger.warning("Lever fetch failed for %s: %s", site, exc)
        return []

    postings: list[JobPosting] = []
    for item in (data if isinstance(data, list) else [])[:limit]:
        desc = _strip_html(item.get("descriptionPlain") or item.get("description", ""))
        hosted_url = item.get("hostedUrl", "")
        apply_url = item.get("applyUrl") or hosted_url
        loc = (item.get("categories") or {}).get("location", "")
        postings.append(
            JobPosting(
                job_id=_make_job_id("lever", f"{site}:{item.get('id')}"),
                source="lever",
                company=site,
                title=item.get("text", "Untitled Role"),
                url=hosted_url,
                apply_url=apply_url,
                location=loc,
                description=desc,
                company_domain=f"{site}.com",
                contact_emails=_extract_emails(desc),
                metadata={"lever_site": site, "ats_job_id": str(item.get("id", ""))},
            )
        )
    return postings


def fetch_ashby_jobs(board_name: str, limit: int = 25) -> list[JobPosting]:
    url = f"https://api.ashbyhq.com/posting-api/job-board/{board_name}"
    try:
        data = _http_get_json(url)
    except Exception as exc:
        logger.warning("Ashby fetch failed for %s: %s", board_name, exc)
        return []

    postings: list[JobPosting] = []
    for item in data.get("jobs", [])[:limit]:
        desc = _strip_html(item.get("descriptionPlain") or item.get("descriptionHtml", ""))
        job_url = item.get("jobUrl", "")
        postings.append(
            JobPosting(
                job_id=_make_job_id("ashby", f"{board_name}:{item.get('id')}"),
                source="ashby",
                company=board_name,
                title=item.get("title", "Untitled Role"),
                url=job_url,
                apply_url=item.get("applyUrl") or job_url,
                location=item.get("location", ""),
                description=desc,
                company_domain=f"{board_name}.com",
                contact_emails=_extract_emails(desc),
                metadata={"ashby_board": board_name, "ats_job_id": str(item.get("id", ""))},
            )
        )
    return postings


def fetch_remotive_jobs(category: str, limit: int = 25) -> list[JobPosting]:
    url = f"https://remotive.com/api/remote-jobs?category={urllib.parse.quote(category)}&limit={limit}"
    try:
        data = _http_get_json(url)
    except Exception as exc:
        logger.warning("Remotive fetch failed for %s: %s", category, exc)
        return []

    postings: list[JobPosting] = []
    for item in data.get("jobs", [])[:limit]:
        desc = _strip_html(item.get("description", ""))
        company = item.get("company_name", "Unknown")
        job_url = item.get("url", "")
        postings.append(
            JobPosting(
                job_id=_make_job_id("remotive", str(item.get("id", job_url))),
                source="remotive",
                company=company,
                title=item.get("title", "Untitled Role"),
                url=job_url,
                apply_url=job_url,
                location=item.get("candidate_required_location", "Remote"),
                description=desc,
                company_domain=_extract_domain(item.get("company_url", "")),
                contact_emails=_extract_emails(desc),
            )
        )
    return postings


def fetch_rss_jobs(feed_url: str, limit: int = 25) -> list[JobPosting]:
    try:
        raw_xml = _http_get_text(feed_url)
        root = ET.fromstring(raw_xml)
    except Exception as exc:
        logger.warning("RSS fetch failed for %s: %s", feed_url, exc)
        return []

    postings: list[JobPosting] = []
    items = root.findall(".//item") or root.findall(".//{http://www.w3.org/2005/Atom}entry")
    for item in items[:limit]:
        title = (item.findtext("title") or item.findtext("{http://www.w3.org/2005/Atom}title") or "").strip()
        link = (item.findtext("link") or "").strip()
        if not link:
            link_el = item.find("{http://www.w3.org/2005/Atom}link")
            if link_el is not None:
                link = link_el.attrib.get("href", "")
        desc = _strip_html(
            item.findtext("description")
            or item.findtext("{http://www.w3.org/2005/Atom}summary")
            or ""
        )
        company = title.split(" at ")[-1].strip() if " at " in title else _extract_domain(link) or "Unknown"
        postings.append(
            JobPosting(
                job_id=_make_job_id("rss", link or title),
                source="rss",
                company=company,
                title=title or "Untitled Role",
                url=link,
                apply_url=link,
                description=desc,
                company_domain=_extract_domain(link),
                contact_emails=_extract_emails(desc),
            )
        )
    return postings


def _inspect_public_post_url(url: str) -> tuple[str, str, list[str]]:
    """Fetch public HTML metadata from a linked post without bypassing logins/CAPTCHAs."""
    if not url or not url.startswith(("http://", "https://")):
        return "", "", []
    try:
        raw_html = _http_get_text(url, timeout=10)
    except Exception:
        return "", "", []

    # Respect login walls / anti-bot pages rather than attempting any bypass.
    lower = raw_html.lower()
    if any(marker in lower for marker in ("captcha", "authwall", "verify you are human")):
        return "", "", []

    title_match = re.search(r"<title[^>]*>(.*?)</title>", raw_html, re.I | re.S)
    page_title = _strip_html(title_match.group(1)) if title_match else ""
    body_text = _strip_html(raw_html)[:4000]
    emails = _extract_emails(body_text)
    return page_title, body_text, emails


def load_linked_posts(
    posts_file: str,
    storage: PipelineStorage | None = None,
    fetch_remote: bool = True,
) -> list[JobPosting]:
    """Load linked job posts from a JSON file and/or the SQLite queue."""
    records: list[dict[str, Any]] = []
    if posts_file and Path(posts_file).exists():
        try:
            loaded = json.loads(Path(posts_file).read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                records.extend(loaded)
        except Exception as exc:
            logger.warning("Failed to parse linked posts file %s: %s", posts_file, exc)

    if storage is not None:
        records.extend(storage.get_pending_linked_posts())

    postings: list[JobPosting] = []
    for rec in records:
        post_url = rec.get("post_url") or rec.get("url") or ""
        post_text = rec.get("post_text") or rec.get("description") or ""
        apply_url = rec.get("apply_url") or ""
        title = rec.get("title") or ""
        company = rec.get("company") or ""
        author = rec.get("post_author") or rec.get("founder_name") or ""
        domain = rec.get("company_domain") or _extract_domain(apply_url)

        emails = list(rec.get("contact_emails") or [])
        emails.extend(_extract_emails(post_text))

        if fetch_remote and post_url and not post_text:
            page_title, fetched_text, fetched_emails = _inspect_public_post_url(post_url)
            title = title or page_title
            post_text = fetched_text
            emails.extend(fetched_emails)

        if not apply_url and post_text:
            urls = URL_RE.findall(post_text)
            if urls:
                apply_url = urls[0]
                domain = domain or _extract_domain(apply_url)

        if not domain and emails:
            domain = emails[0].split("@", 1)[-1].lower()

        postings.append(
            JobPosting(
                job_id=_make_job_id("linked_post", post_url or f"{company}:{title}"),
                source="linked_post",
                company=company or (domain.split(".")[0].title() if domain else "Startup"),
                title=title or "Role from Linked Post",
                url=post_url or apply_url,
                apply_url=apply_url or post_url,
                location=rec.get("location", "Remote"),
                description=post_text,
                company_domain=domain,
                post_url=post_url,
                post_author=author,
                post_text=post_text,
                contact_emails=sorted(set(emails)),
                metadata={"from_linked_post": True},
            )
        )
    return postings


def discover_all_jobs(
    sources_cfg: SourcesConfig,
    storage: PipelineStorage | None = None,
    offline: bool = False,
) -> list[JobPosting]:
    """Aggregate jobs from all configured sources."""
    jobs: list[JobPosting] = []
    jobs.extend(
        load_linked_posts(
            sources_cfg.linked_posts_file,
            storage=storage,
            fetch_remote=not offline,
        )
    )
    if offline:
        return jobs

    limit = sources_cfg.max_jobs_per_source
    for board in sources_cfg.greenhouse_boards:
        jobs.extend(fetch_greenhouse_jobs(board, limit=limit))
    for site in sources_cfg.lever_boards:
        jobs.extend(fetch_lever_jobs(site, limit=limit))
    for board in sources_cfg.ashby_boards:
        jobs.extend(fetch_ashby_jobs(board, limit=limit))
    for category in sources_cfg.remotive_categories:
        jobs.extend(fetch_remotive_jobs(category, limit=limit))
    for feed in sources_cfg.rss_feeds:
        jobs.extend(fetch_rss_jobs(feed, limit=limit))

    # Deduplicate by job_id while preserving order.
    deduped: dict[str, JobPosting] = {}
    for job in jobs:
        deduped.setdefault(job.job_id, job)
    return list(deduped.values())
