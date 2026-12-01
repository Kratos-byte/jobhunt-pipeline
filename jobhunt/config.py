"""Configuration and environment loading for the job hunting pipeline."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def load_dotenv_file(dotenv_path: Path) -> None:
    """Minimal .env loader that does not require python-dotenv."""
    if not dotenv_path.exists():
        return
    for raw_line in dotenv_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


@dataclass
class CandidateConfig:
    resume_path: str = "sample_resume.md"
    full_name: str = ""
    email: str = ""
    phone: str = ""
    linkedin_url: str = ""
    github_url: str = ""
    portfolio_url: str = ""
    target_roles: list[str] = field(
        default_factory=lambda: [
            "software engineer",
            "software engineering intern",
            "backend",
            "full stack",
            "machine learning",
            "ai engineer",
            "intern",
        ]
    )
    preferred_locations: list[str] = field(
        default_factory=lambda: ["remote", "united states", "san francisco", "new york"]
    )
    excluded_keywords: list[str] = field(
        default_factory=lambda: ["staff", "principal", "director", "vp ", "10+ years", "senior manager"]
    )
    internships_only: bool = False
    min_match_score: float = 55.0


@dataclass
class SourcesConfig:
    greenhouse_boards: list[str] = field(default_factory=list)
    lever_boards: list[str] = field(default_factory=list)
    ashby_boards: list[str] = field(default_factory=list)
    remotive_categories: list[str] = field(default_factory=lambda: ["software-dev"])
    rss_feeds: list[str] = field(default_factory=list)
    linked_posts_file: str = "sample_linked_posts.json"
    max_jobs_per_source: int = 25


@dataclass
class OutreachConfig:
    mode: str = "draft"  # draft | send
    daily_email_limit: int = 15
    max_emails_per_company: int = 1
    outbox_dir: str = "data/outbox"
    suppression_domains: list[str] = field(default_factory=list)
    sender_name: str = ""
    sender_email: str = ""
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587


@dataclass
class ApplicationConfig:
    mode: str = "packet"  # packet | auto_api (only submits via official ATS APIs without CAPTCHA)
    daily_application_limit: int = 20
    packets_dir: str = "data/applications"


@dataclass
class PipelineConfig:
    db_path: str = "data/pipeline.db"
    interval_minutes: int = 180
    candidate: CandidateConfig = field(default_factory=CandidateConfig)
    sources: SourcesConfig = field(default_factory=SourcesConfig)
    outreach: OutreachConfig = field(default_factory=OutreachConfig)
    application: ApplicationConfig = field(default_factory=ApplicationConfig)

    @classmethod
    def from_file(cls, path: str | Path) -> "PipelineConfig":
        config_path = Path(path)
        if not config_path.exists():
            raise FileNotFoundError(f"Config file not found: {config_path}")

        raw_text = config_path.read_text(encoding="utf-8")
        if config_path.suffix.lower() in {".yaml", ".yml"}:
            try:
                import yaml  # type: ignore
            except ImportError as exc:
                raise RuntimeError(
                    "PyYAML is required to load .yaml configs. Install pyyaml or use JSON."
                ) from exc
            data = yaml.safe_load(raw_text) or {}
        else:
            data = json.loads(raw_text)

        return cls.from_dict(data)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PipelineConfig":
        return cls(
            db_path=data.get("db_path", "data/pipeline.db"),
            interval_minutes=int(data.get("interval_minutes", 180)),
            candidate=CandidateConfig(**data.get("candidate", {})),
            sources=SourcesConfig(**data.get("sources", {})),
            outreach=OutreachConfig(**data.get("outreach", {})),
            application=ApplicationConfig(**data.get("application", {})),
        )
