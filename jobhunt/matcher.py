"""Resume-to-job matching with optional LLM scoring and deterministic fallback."""

from __future__ import annotations

import json
import logging
import os
import re
import urllib.request
from typing import Any

from .config import CandidateConfig
from .models import JobPosting, MatchResult, ResumeProfile
from .resume_parser import COMMON_TECH_SKILLS

logger = logging.getLogger(__name__)


def _is_internship(job: JobPosting) -> bool:
    haystack = f"{job.title} {job.description[:400]}".lower()
    return bool(re.search(r"\b(intern|internship|co-op|coop|summer 202\d)\b", haystack))


def _deterministic_score(
    resume: ResumeProfile,
    job: JobPosting,
    candidate_cfg: CandidateConfig,
) -> MatchResult:
    title_l = job.title.lower()
    desc_l = f"{job.title}\n{job.description}\n{job.post_text}".lower()
    loc_l = job.location.lower()
    is_intern = _is_internship(job)

    # Hard exclusion checks
    for bad in candidate_cfg.excluded_keywords:
        if bad.lower() in title_l:
            return MatchResult(
                job=job,
                score=5.0,
                rationale=f"Excluded keyword '{bad}' found in title.",
                is_internship=is_intern,
                recommended=False,
            )

    if candidate_cfg.internships_only and not is_intern:
        return MatchResult(
            job=job,
            score=15.0,
            rationale="Filtered out because internships_only is enabled.",
            is_internship=False,
            recommended=False,
        )

    # 1. Role title alignment (0 - 35 points) using word-boundary matching
    role_hits = [
        r
        for r in candidate_cfg.target_roles
        if re.search(rf"(?<![a-z0-9]){re.escape(r.lower())}(?![a-z0-9])", title_l)
    ]
    role_score = 35.0 if role_hits else (
        10.0
        if any(
            re.search(rf"(?<![a-z0-9]){re.escape(r.lower())}(?![a-z0-9])", desc_l)
            for r in candidate_cfg.target_roles
        )
        else 0.0
    )

    # 2. Skill overlap (0 - 50 points)
    job_skills = [
        skill
        for skill in COMMON_TECH_SKILLS
        if re.search(rf"(?<![a-z0-9]){re.escape(skill)}(?![a-z0-9])", desc_l)
    ]
    resume_skills_set = set(resume.skills)
    matched_skills = sorted(set(job_skills) & resume_skills_set)
    missing_skills = sorted(set(job_skills) - resume_skills_set)

    if job_skills:
        overlap_ratio = len(matched_skills) / max(len(job_skills), 1)
        # Blend overlap ratio with absolute count so a 1-of-1 non-tech posting cannot max out skill score
        skill_score = min(50.0, overlap_ratio * 25.0 + min(len(matched_skills) * 6.0, 25.0))
    else:
        skill_score = 10.0

    # Penalize roles with zero title alignment and fewer than 2 matched tech skills
    if not role_hits and len(matched_skills) < 2:
        skill_score = min(skill_score, 15.0)

    # 3. Location preference (0 - 15 points)
    loc_score = 15.0
    if candidate_cfg.preferred_locations:
        if any(pref.lower() in loc_l for pref in candidate_cfg.preferred_locations) or "remote" in loc_l:
            loc_score = 15.0
        elif not loc_l:
            loc_score = 10.0
        else:
            loc_score = 5.0

    total = round(min(100.0, role_score + skill_score + loc_score), 1)
    recommended = total >= candidate_cfg.min_match_score
    rationale = (
        f"Role hits: {role_hits or ['general']}; "
        f"matched skills ({len(matched_skills)}): {', '.join(matched_skills[:6]) or 'none'}."
    )
    return MatchResult(
        job=job,
        score=total,
        matched_skills=matched_skills,
        missing_skills=missing_skills[:8],
        rationale=rationale,
        is_internship=is_intern,
        recommended=recommended,
    )


def _llm_score(
    resume: ResumeProfile,
    job: JobPosting,
    candidate_cfg: CandidateConfig,
) -> MatchResult | None:
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        return None

    base_url = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.environ.get("LLM_MODEL", "gpt-4o-mini")

    prompt = (
        "You are an expert technical recruiter. Score how well this candidate matches the job.\n"
        "Return strict JSON with keys: score (0-100 number), matched_skills (list of strings), "
        "missing_skills (list of strings), rationale (1-2 sentences).\n\n"
        f"CANDIDATE RESUME:\n{resume.raw_text[:3000]}\n\n"
        f"JOB TITLE: {job.title}\nCOMPANY: {job.company}\nLOCATION: {job.location}\n"
        f"DESCRIPTION:\n{(job.description or job.post_text)[:3000]}"
    )

    payload: dict[str, Any] = {
        "model": model,
        "temperature": 0.1,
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
            body = json.loads(resp.read().decode("utf-8"))
        content = body["choices"][0]["message"]["content"]
        parsed = json.loads(content)
        score = float(parsed.get("score", 0.0))
        is_intern = _is_internship(job)
        if candidate_cfg.internships_only and not is_intern:
            score = min(score, 20.0)
        return MatchResult(
            job=job,
            score=round(max(0.0, min(100.0, score)), 1),
            matched_skills=list(parsed.get("matched_skills", []))[:10],
            missing_skills=list(parsed.get("missing_skills", []))[:10],
            rationale=str(parsed.get("rationale", "")),
            is_internship=is_intern,
            recommended=score >= candidate_cfg.min_match_score,
        )
    except Exception as exc:
        logger.warning("LLM scoring failed, falling back to deterministic scorer: %s", exc)
        return None


def score_job(
    resume: ResumeProfile,
    job: JobPosting,
    candidate_cfg: CandidateConfig,
    use_llm: bool = True,
) -> MatchResult:
    if use_llm:
        llm_result = _llm_score(resume, job, candidate_cfg)
        if llm_result is not None:
            return llm_result
    return _deterministic_score(resume, job, candidate_cfg)
