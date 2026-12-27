"""Daily LinkedIn post. Usage: python src/main.py [--dry-run] [--draft-file FILE]"""
import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
import yaml

import content
import linkedin

ROOT = Path(__file__).resolve().parent.parent
LOG = ROOT / "posted_log.json"


def open_issue(title, body):
    """Open a GitHub Issue, unless one with the same title is already open."""
    repo, token = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_TOKEN")
    if not (repo and token):
        print(f"[issue] {title}\n{body}")
        return
    url = f"https://api.github.com/repos/{repo}/issues"
    head = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    r = requests.get(url, headers=head, params={"state": "open", "per_page": 100}, timeout=30)
    if r.ok and any(i["title"] == title for i in r.json()):
        return
    requests.post(url, headers=head, json={"title": title, "body": body}, timeout=30).raise_for_status()
    print("Opened issue:", title)


def save(log, **entry):
    log.append(entry)
    LOG.write_text(json.dumps(log, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def run(dry_run=False, draft_file=None, now=None):
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    plan = yaml.safe_load((ROOT / "topics.yaml").read_text(encoding="utf-8"))
    log = json.loads(LOG.read_text(encoding="utf-8"))
    if cfg["target_type"] not in ("person", "organization"):
        sys.exit("target_type must be person or organization")
    live = cfg.get("publish_enabled") is True
    if not live and os.environ.get("GITHUB_EVENT_NAME") == "schedule":
        print("Not live yet: publish_enabled is false in config.yaml. Skipping the daily run.")
        return 0
    if not dry_run and not live:
        print("publish_enabled is not true in config.yaml, so this is a dry run.")
        dry_run = True

    now = now or dt.datetime.now(ZoneInfo(cfg["timezone"]))
    today = now.date().isoformat()
    topic, industry = plan["topics"][now.day], plan["industries"][now.month]
    image = ROOT / "images" / f"{now.day}.png"
    if not image.exists():
        sys.exit(f"Missing image {image.name}")
    base = dict(date=today, topic=topic, industry=industry)
    print(f"{today} | {topic} | {industry} | target: {cfg['target_type']} | dry_run: {dry_run}")

    if not dry_run and any(e["date"] == today and e.get("status") in ("posted", "unknown") for e in log):
        print("Already posted today, nothing to do.")
        return 0

    # 1. Text
    if draft_file:
        text = Path(draft_file).read_text(encoding="utf-8").strip()
        problems = content.validate(text, cfg, log)
    else:
        key = os.environ.get("GEMINI_API_KEY")
        if not key:
            sys.exit("GEMINI_API_KEY is not set")
        try:
            text, problems = content.write_post(cfg, topic, industry, log, key)
        except content.GeminiError as e:
            print("Gemini failed:", e)
            if not dry_run:
                open_issue(f"Gemini failed on {today}", f"No post was made.\n\n{e}")
                save(log, **base, status="gemini_failed")
            return 1

    print(f"\n----- DRAFT -----\n{text}\n-----------------\nImage: images/{image.name}\n")
    if problems:
        print("Needs review:", "; ".join(problems))
        if not dry_run:
            open_issue(f"Review needed: LinkedIn draft {today}",
                       "Not posted. Problems: " + "; ".join(problems) +
                       f"\n\nImage: images/{image.name}\n\n~~~text\n{text}\n~~~")
            save(log, **base, status="review_required")
        return 1 if dry_run else 0

    # 2. LinkedIn
    env = os.environ
    if dry_run and not (env.get("LINKEDIN_REFRESH_TOKEN") or env.get("LINKEDIN_ACCESS_TOKEN")):
        print("Draft is valid. LinkedIn token not set yet, so the login check was skipped.")
        return 0
    creating = False
    try:
        token, days = linkedin.get_token(env)
        if days is not None:
            print(f"LinkedIn login is valid for about {days} more days.")
            if days <= cfg["token_warning_days"]:
                open_issue("Re-authorize LinkedIn soon",
                           "The LinkedIn login is about to expire. Run auth_linkedin.py and update the "
                           "secret. Steps are in README.md.")
        client = linkedin.Client(token, cfg["linkedin_version"])
        author = client.author(cfg)
        if dry_run:
            print("LinkedIn login works. Dry run: nothing was uploaded or posted.")
            return 0
        image_urn = client.upload_image(author, image)
        creating = True
        urn = client.create_post(author, text, image_urn, f"Infographic: {topic}")
    except linkedin.AuthError as e:
        print("LinkedIn login problem:", e)
        open_issue("LinkedIn login failed: please re-authorize",
                   f"No post was made on {today}.\n\n{e}\n\nRun auth_linkedin.py and update the secret. "
                   "Steps are in README.md.")
        if not dry_run:
            save(log, **base, status="auth_failed")
        return 1
    except (linkedin.LinkedInError, requests.RequestException) as e:
        # Lost connection while creating: it may be live, so do not post again today.
        unsure = creating and isinstance(e, requests.RequestException)
        reason = str(e) if isinstance(e, linkedin.LinkedInError) else type(e).__name__
        print("LinkedIn error:", reason)
        if not dry_run:
            note = "The connection dropped, so check your profile: the post may be live." if unsure \
                else "No post was made."
            open_issue(f"LinkedIn post failed on {today}", f"{note}\n\n{reason}\n\n~~~text\n{text}\n~~~")
            save(log, **base, status="unknown" if unsure else "failed")
        return 1

    save(log, **base, status="posted", post_urn=urn, first_line=content.first_line(text))
    print("Posted:", urn)
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--draft-file", help="use this text instead of calling Gemini")
    a = p.parse_args()
    sys.exit(run(a.dry_run or os.environ.get("DRY_RUN", "").lower() == "true", a.draft_file))
