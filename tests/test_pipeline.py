"""Unit and end-to-end tests for the autonomous job hunting and founder outreach pipeline."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from jobhunt.config import (
    ApplicationConfig,
    CandidateConfig,
    OutreachConfig,
    PipelineConfig,
    SourcesConfig,
)
from jobhunt.pipeline import run_once
from jobhunt.resume_parser import parse_resume
from jobhunt.storage import PipelineStorage


class PipelineEndToEndTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

        self.resume_path = self.root / "resume.md"
        self.resume_path.write_text(
            "# Alex Rivera\n"
            "alex@example.com | https://github.com/alexrivera\n"
            "Skills: Python, FastAPI, PostgreSQL, TypeScript, React, Next.js, Docker, AWS, LLM\n",
            encoding="utf-8",
        )

        self.posts_path = self.root / "linked_posts.json"
        self.posts_path.write_text(
            json.dumps(
                [
                    {
                        "post_url": "https://www.linkedin.com/posts/maya-acmeai-swe-intern",
                        "post_author": "Maya Chen",
                        "company": "AcmeAI",
                        "company_domain": "acmeai.dev",
                        "title": "Software Engineering Intern (Python & LLM)",
                        "location": "Remote",
                        "apply_url": "https://acmeai.dev/careers/intern",
                        "post_text": "Hiring a Software Engineering Intern skilled in Python, FastAPI, PostgreSQL, Docker, and LLM! Email maya@acmeai.dev.",
                    },
                    {
                        "post_url": "https://www.linkedin.com/posts/corp-vp-sales",
                        "post_author": "Pat Jordan",
                        "company": "BigCorp",
                        "company_domain": "bigcorp.com",
                        "title": "VP of Enterprise Sales",
                        "location": "London",
                        "apply_url": "https://bigcorp.com/vp-sales",
                        "post_text": "Need a VP of Sales with 15+ years experience. Email pat@bigcorp.com.",
                    },
                ]
            ),
            encoding="utf-8",
        )

        self.config = PipelineConfig(
            db_path=str(self.root / "data" / "pipeline.db"),
            candidate=CandidateConfig(
                resume_path=str(self.resume_path),
                target_roles=["software engineering intern", "software engineer", "full stack"],
                preferred_locations=["remote"],
                excluded_keywords=["vp ", "director"],
                min_match_score=55.0,
            ),
            sources=SourcesConfig(
                linked_posts_file=str(self.posts_path),
            ),
            outreach=OutreachConfig(
                mode="draft",
                outbox_dir=str(self.root / "data" / "outbox"),
                daily_email_limit=10,
                max_emails_per_company=1,
            ),
            application=ApplicationConfig(
                mode="packet",
                packets_dir=str(self.root / "data" / "applications"),
            ),
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_resume_parser_extracts_profile_and_skills(self) -> None:
        profile = parse_resume(self.config.candidate)
        self.assertEqual(profile.full_name, "Alex Rivera")
        self.assertEqual(profile.email, "alex@example.com")
        self.assertIn("python", profile.skills)
        self.assertIn("fastapi", profile.skills)
        self.assertIn("llm", profile.skills)

    def test_end_to_end_offline_cycle_and_deduplication(self) -> None:
        # First run discovers 2 linked posts, matches 1 (excludes VP Sales),
        # generates 1 application packet, and drafts 1 founder email.
        summary1 = run_once(self.config, dry_run=True, offline=True, use_llm=False)
        self.assertEqual(summary1["discovered"], 2)
        self.assertEqual(summary1["matched"], 1)
        self.assertEqual(summary1["applications_prepared"], 1)
        self.assertEqual(summary1["emails_drafted"], 1)
        self.assertEqual(summary1["emails_sent"], 0)

        outbox_files = list((self.root / "data" / "outbox").glob("*.md"))
        self.assertEqual(len(outbox_files), 1)
        draft_text = outbox_files[0].read_text(encoding="utf-8")
        self.assertIn("maya@acmeai.dev", draft_text)
        self.assertIn("https://www.linkedin.com/posts/maya-acmeai-swe-intern", draft_text)

        packet_files = list((self.root / "data" / "applications").glob("*.json"))
        self.assertEqual(len(packet_files), 1)

        # Second run should deduplicate everything cleanly (0 new jobs, 0 duplicate emails)
        summary2 = run_once(self.config, dry_run=True, offline=True, use_llm=False)
        self.assertEqual(summary2["discovered"], 0)
        self.assertEqual(summary2["emails_drafted"], 0)

    def test_queued_linked_post_is_processed(self) -> None:
        storage = PipelineStorage(self.config.db_path)
        storage.enqueue_linked_post(
            url="https://www.linkedin.com/posts/founder-queued-role",
            company="QueuedAI",
            title="Full Stack Software Engineer",
            post_text="Hiring a Full Stack Software Engineer with TypeScript, React, Python, AWS. Email founder@queuedai.io",
            apply_url="https://queuedai.io/apply",
        )
        storage.close()

        summary = run_once(self.config, dry_run=True, offline=True, use_llm=False)
        self.assertEqual(summary["discovered"], 3)
        self.assertEqual(summary["matched"], 2)
        self.assertEqual(summary["emails_drafted"], 2)


if __name__ == "__main__":
    unittest.main()
