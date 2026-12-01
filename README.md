# Autonomous 24/7 Job & Internship Hunting + Founder Outreach Pipeline

An end-to-end Python pipeline that runs 24/7 in the cloud (even when your laptop is off) to:

1. **Discover jobs & internships** from public ATS boards (Greenhouse, Lever, Ashby), Remotive, RSS feeds, and **linked job posts** (e.g., founder posts on LinkedIn/X/blogs).
2. **Match against your resume** (`.pdf`, `.docx`, `.md`, `.txt`) using either an OpenAI-compatible LLM or a built-in deterministic skill/role/location scorer.
3. **Prepare tailored application packets** (cover note, candidate profile, direct apply link) in `data/applications/` without bypassing CAPTCHAs or login walls.
4. **Find & email founders** by extracting contact emails from linked posts and optionally enriching domains via Hunter.io / Apollo.io—writing personalized emails referencing the specific linked post.
5. **Prevent duplicates & enforce daily quotas** using SQLite (`data/pipeline.db`), and send run digests to Slack, Discord, or Telegram.

## Quick Start (Local Dry Run)

```bash
# 1. Copy example config and env files
cp config.example.json config.json
cp .env.example .env

# 2. Optional: install PDF/DOCX/YAML extras (core pipeline uses Python stdlib only)
pip install -r requirements.txt

# 3. Run an offline dry-run with the included sample resume & linked posts
python3 -m jobhunt --config config.example.json run --dry-run --offline

# 4. Check pipeline status
python3 -m jobhunt --config config.example.json status
```

Inspect the generated outputs:
- Application packets: `data/applications/`
- Founder email drafts: `data/outbox/`
- State database: `data/pipeline.db`

## Adding Linked Job Posts

You can add linked founder posts in two ways:
- Append entries to `sample_linked_posts.json` (or your configured `sources.linked_posts_file`), **or**
- Queue them from the CLI:

```bash
python3 -m jobhunt --config config.json add-post "https://www.linkedin.com/posts/..." \
  --company "AcmeAI" \
  --title "Software Engineering Intern" \
  --apply-url "https://acmeai.dev/careers/intern" \
  --text "Hiring a Python/LLM intern, email founder@acmeai.dev"
```

## Enabling Auto-Send for Founder Emails

By default, `outreach.mode` is `"draft"` so every email is written to `data/outbox/` for review.
To enable automatic sending:
1. Set `"mode": "send"` and adjust `daily_email_limit` in `config.json`.
2. Add either `RESEND_API_KEY` or `SMTP_USERNAME` + `SMTP_PASSWORD` (e.g., a Gmail App Password) to `.env` (or GitHub Secrets).

## Running 24/7 (Even With Your Laptop Off)

### Option 1: Free 24/7 via GitHub Actions (Recommended)
1. Push this repo to a **private** GitHub repository (with your `config.json` and resume).
2. Add your API keys / SMTP credentials under **Settings → Secrets and variables → Actions**.
3. The included workflow `.github/workflows/job_hunt.yml` automatically runs every **3 hours, 24/7**, persists `data/pipeline.db`, and sends you Slack/Discord/Telegram digests.

### Option 2: Always-On Docker / VPS / Railway / Render
```bash
docker compose up -d --build
```
The container runs `python3 -m jobhunt --config config.json daemon` continuously on `interval_minutes`.

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```
