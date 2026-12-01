"""Resume parsing for PDF, Markdown, and plain text resumes."""

from __future__ import annotations

import re
from pathlib import Path

from .config import CandidateConfig
from .models import ResumeProfile

COMMON_TECH_SKILLS = [
    "python",
    "typescript",
    "javascript",
    "react",
    "react.js",
    "next.js",
    "node.js",
    "express",
    "express.js",
    "vite",
    "zod",
    "fastapi",
    "django",
    "flask",
    "go",
    "golang",
    "rust",
    "java",
    "c++",
    "sql",
    "mysql",
    "postgresql",
    "postgres",
    "mongodb",
    "redis",
    "jwt",
    "oauth",
    "html5",
    "css3",
    "docker",
    "kubernetes",
    "aws",
    "gcp",
    "azure",
    "render",
    "terraform",
    "pytorch",
    "tensorflow",
    "scikit-learn",
    "langchain",
    "llm",
    "machine learning",
    "deep learning",
    "nlp",
    "computer vision",
    "graphql",
    "rest",
    "git",
    "linux",
    "ci/cd",
    "github actions",
    "spark",
    "kafka",
    "airflow",
    "tailwind",
    "figma",
]

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?:\+?\d{1,3}[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}")
LINKEDIN_RE = re.compile(r"https?://(?:www\.)?linkedin\.com/in/[A-Za-z0-9_-]+/?", re.I)
GITHUB_RE = re.compile(r"https?://(?:www\.)?github\.com/[A-Za-z0-9_-]+/?", re.I)


def extract_text_from_file(path: Path) -> str:
    if not path.exists():
        raise FileNotFoundError(f"Resume file not found: {path}")

    suffix = path.suffix.lower()
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader  # type: ignore
        except ImportError as exc:
            raise RuntimeError(
                "pypdf is required to read PDF resumes. Install it via `pip install pypdf` or use a .md/.txt resume."
            ) from exc
        reader = PdfReader(str(path))
        return "\n".join((page.extract_text() or "") for page in reader.pages)

    if suffix == ".docx":
        try:
            import docx  # type: ignore
        except ImportError as exc:
            raise RuntimeError(
                "python-docx is required to read DOCX resumes. Install it via `pip install python-docx`."
            ) from exc
        document = docx.Document(str(path))
        return "\n".join(p.text for p in document.paragraphs)

    return path.read_text(encoding="utf-8")


def parse_resume(candidate_cfg: CandidateConfig) -> ResumeProfile:
    resume_path = Path(candidate_cfg.resume_path)
    raw_text = extract_text_from_file(resume_path)
    lowered = raw_text.lower()

    found_skills = [
        skill
        for skill in COMMON_TECH_SKILLS
        if re.search(rf"(?<![a-z0-9]){re.escape(skill)}(?![a-z0-9])", lowered)
    ]

    email_match = EMAIL_RE.search(raw_text)
    phone_match = PHONE_RE.search(raw_text)
    linkedin_match = LINKEDIN_RE.search(raw_text)
    github_match = GITHUB_RE.search(raw_text)

    first_nonempty_line = next(
        (line.strip("# ").strip() for line in raw_text.splitlines() if line.strip()),
        "",
    )
    summary_lines = [line.strip() for line in raw_text.splitlines() if line.strip()][:8]

    return ResumeProfile(
        raw_text=raw_text,
        full_name=candidate_cfg.full_name or first_nonempty_line,
        email=candidate_cfg.email or (email_match.group(0) if email_match else ""),
        phone=candidate_cfg.phone or (phone_match.group(0) if phone_match else ""),
        linkedin_url=candidate_cfg.linkedin_url
        or (linkedin_match.group(0) if linkedin_match else ""),
        github_url=candidate_cfg.github_url
        or (github_match.group(0) if github_match else ""),
        portfolio_url=candidate_cfg.portfolio_url,
        skills=sorted(set(found_skills)),
        keywords=sorted(set(found_skills + [r.lower() for r in candidate_cfg.target_roles])),
        summary=" | ".join(summary_lines)[:600],
        source_path=str(resume_path),
    )
