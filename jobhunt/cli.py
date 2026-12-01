"""CLI entrypoint for the autonomous job hunting and founder outreach pipeline."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from .config import PipelineConfig, load_dotenv_file
from .pipeline import run_daemon, run_once
from .storage import PipelineStorage


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="jobhunt",
        description="Autonomous 24/7 job/internship hunting and founder outreach pipeline.",
    )
    parser.add_argument(
        "--config",
        default="config.example.json",
        help="Path to pipeline JSON/YAML config file (default: config.example.json).",
    )
    parser.add_argument(
        "--env",
        default=".env",
        help="Path to .env file with API keys and SMTP credentials (default: .env).",
    )
    parser.add_argument("--verbose", action="store_true", help="Enable debug logging.")

    sub = parser.add_subparsers(dest="command", required=True)

    run_cmd = sub.add_parser("run", help="Run one complete pipeline cycle.")
    run_cmd.add_argument("--dry-run", action="store_true", help="Draft only; do not send emails or notifications.")
    run_cmd.add_argument("--offline", action="store_true", help="Only process local linked posts; skip network calls.")
    run_cmd.add_argument("--no-llm", action="store_true", help="Use deterministic scorer and templates.")

    daemon_cmd = sub.add_parser("daemon", help="Run continuously on interval_minutes for 24/7 execution.")
    daemon_cmd.add_argument("--dry-run", action="store_true", help="Draft only; do not send emails.")
    daemon_cmd.add_argument("--offline", action="store_true", help="Skip external network calls.")
    daemon_cmd.add_argument("--no-llm", action="store_true", help="Use deterministic scorer and templates.")

    add_post_cmd = sub.add_parser("add-post", help="Queue a linked job post URL for the next cycle.")
    add_post_cmd.add_argument("url", help="Linked job post URL (e.g. LinkedIn, X, startup blog).")
    add_post_cmd.add_argument("--company", default="", help="Company name.")
    add_post_cmd.add_argument("--title", default="", help="Role title.")
    add_post_cmd.add_argument("--apply-url", default="", help="Direct application URL.")
    add_post_cmd.add_argument("--text", default="", help="Post text / founder note.")

    sub.add_parser("status", help="Show cumulative pipeline stats from SQLite.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    load_dotenv_file(Path(args.env))
    config = PipelineConfig.from_file(args.config)

    if args.command == "run":
        summary = run_once(
            config=config,
            dry_run=args.dry_run,
            offline=args.offline,
            use_llm=not args.no_llm,
        )
        print(json.dumps(summary, indent=2))
        return 0

    if args.command == "daemon":
        run_daemon(
            config=config,
            dry_run=args.dry_run,
            offline=args.offline,
            use_llm=not args.no_llm,
        )
        return 0

    if args.command == "add-post":
        storage = PipelineStorage(config.db_path)
        try:
            storage.enqueue_linked_post(
                url=args.url,
                company=args.company,
                title=args.title,
                post_text=args.text,
                apply_url=args.apply_url,
            )
            print(f"Queued linked post: {args.url}")
        finally:
            storage.close()
        return 0

    if args.command == "status":
        storage = PipelineStorage(config.db_path)
        try:
            print(json.dumps(storage.get_summary_stats(), indent=2))
        finally:
            storage.close()
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
