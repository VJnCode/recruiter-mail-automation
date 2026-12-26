"""
Recruiter outreach automation.

Usage:
  recruiter-mailer-cli                 # DRY RUN: preview who gets what, sends nothing
  recruiter-mailer-cli --send          # actually send first-touch emails
  recruiter-mailer-cli --followups     # preview follow-ups that are due
  recruiter-mailer-cli --followups --send
  recruiter-mailer-cli --test you@gmail.com   # send one sample email to yourself

State is kept in sent_log.csv, so nobody gets the same email twice.
Mark a row's `status` as `replied` (or `skip`) in recruiters.csv to stop all mail to it.
"""

import argparse
import csv
import os
import random
import re
import shutil
import smtplib
import sys
import time
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import make_msgid, formatdate
from pathlib import Path

from . import config

ROOT = config.DATA_DIR
RECRUITERS = ROOT / "recruiters.csv"
LOG = ROOT / "sent_log.csv"
TEMPLATES = ROOT / "templates"
EXAMPLE_TEMPLATES = config.PKG_DIR / "templates_example"
ENV_FILE = ROOT / ".env"
LOG_FIELDS = ["email", "company", "role", "kind", "subject", "message_id", "sent_at"]
STOP_STATUSES = {"replied", "skip", "rejected", "hired", "bounced", "failed"}
FREE_MAIL = {"gmail", "googlemail", "yahoo", "ymail", "outlook", "hotmail", "live", "msn", "icloud", "me",
             "aol", "proton", "protonmail", "rediffmail", "zohomail", "gmx", "mail", "yandex"}
GENERIC_LOCAL = {"hr", "careers", "career", "jobs", "job", "recruit", "recruiting", "recruitment", "recruiter",
                 "talent", "hiring", "info", "contact", "admin", "people", "team", "hello", "support", "apply"}
EMAIL_RE = re.compile(r"^[\w.+'-]+@[\w-]+(\.[\w-]+)+$")


# ---------- helpers ----------

def load_env(override=False):
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                if override:
                    os.environ[k.strip()] = v.strip()
                else:
                    os.environ.setdefault(k.strip(), v.strip())


def save_env(user, password, host="smtp.gmail.com", port="587"):
    ENV_FILE.write_text(
        "# Created by the setup screen. Keep this file private, never commit it.\n"
        f"SMTP_HOST={host}\nSMTP_PORT={port}\nSMTP_USER={user}\nSMTP_PASSWORD={password}\n",
        encoding="utf-8")
    load_env(override=True)


def env_complete():
    return bool(os.environ.get("SMTP_USER") and os.environ.get("SMTP_PASSWORD"))


def ensure_templates():
    """First run: copy the example templates into templates/ (which is yours to edit, not committed)."""
    TEMPLATES.mkdir(exist_ok=True)
    first_time = not tracks()
    for src in EXAMPLE_TEMPLATES.glob("*.txt"):
        dst = TEMPLATES / src.name
        if not dst.exists() and (src.stem == "followup" or first_time):
            shutil.copy(src, dst)


def tracks():
    return sorted(p.stem for p in TEMPLATES.glob("*.txt") if p.stem != "followup")


def daily_limit():
    return min(int(config.PROFILE.get("daily_limit") or config.DAILY_LIMIT), config.GMAIL_HARD_LIMIT)


def sent_today(log=None):
    today = datetime.now().date().isoformat()
    return sum(1 for e in (log if log is not None else read_csv(LOG)) if e.get("sent_at", "").startswith(today))


def company_from_email(email):
    """hr@careers.acme.co.in -> 'Acme'; free-mail addresses -> ''."""
    labels = email.split("@")[-1].lower().split(".")
    labels = [l for l in labels if l not in {"com", "co", "in", "io", "org", "net", "ai", "tech", "us", "uk",
                                             "dev", "app", "biz", "info", "careers", "jobs", "mail", "hr"}]
    if not labels or labels[-1] in FREE_MAIL:
        return ""
    return labels[-1].replace("-", " ").title()


def name_from_email(email):
    """priya.sharma@x.com -> 'Priya Sharma'; hr@x.com -> ''."""
    local = email.split("@")[0].lower()
    m = re.fullmatch(r"([a-z]{2,})[._]([a-z]{2,})", local)
    if m and m.group(1) not in GENERIC_LOCAL and m.group(2) not in GENERIC_LOCAL:
        return f"{m.group(1).title()} {m.group(2).title()}"
    return ""


def default_track():
    t = tracks()
    level_track = "fresher" if config.PROFILE.get("level") == "fresher" else None
    for want in (config.PROFILE.get("default_track"), level_track, config.DEFAULT_TRACK):
        if want in t:
            return want
    return t[0] if t else ""


class _Blank(dict):
    def __missing__(self, k):
        return ""


def key(row):
    return (row["email"].strip().lower(), row["company"].strip().lower(), row["role"].strip().lower())


def read_csv(path):
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8-sig") as f:
        return [{k.strip(): (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(f)]


def append_log(entry):
    new = not LOG.exists()
    with open(LOG, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=LOG_FIELDS)
        if new:
            w.writeheader()
        w.writerow(entry)


def signature():
    p = config.PROFILE
    lines = [p.get("name", "")]
    contact = " | ".join(x for x in (p.get("phone"), p.get("email")) if x)
    if contact:
        lines.append(contact)
    for label, k in (("LinkedIn", "linkedin"), ("GitHub", "github"), ("Portfolio", "portfolio")):
        if p.get(k):
            lines.append(f"{label}: {p[k]}")
    return "\n".join(lines)


def render(template_name, row, extra=None):
    path = TEMPLATES / f"{template_name}.txt"
    if not path.exists():
        sys.exit(f"Template not found: {path}  (check the `track` column)")
    text = path.read_text(encoding="utf-8")
    subject_line, body = text.split("\n", 1)
    if not subject_line.lower().startswith("subject:"):
        sys.exit(f"{path} must start with 'Subject: ...'")

    rname = row.get("name", "")
    custom = row.get("custom_line", "")
    p = config.PROFILE
    values = _Blank({
        **p,                                   # {name}, {email}, {phone}, {headline}, {about}, ...
        "highlights": "\n".join(f"- {h.strip()}" for h in p.get("highlights", "").splitlines() if h.strip()),
        "first_name": rname.split()[0] if rname else "there",
        "recruiter_name": rname or "there",
        "company": row.get("company") or "your company",
        "role": row.get("role") or "Software Developer",
        "job_ref": f" ({row['job_link']})" if row.get("job_link") else "",
        "custom_line": f"\n{custom}\n" if custom else "",
        "signature": signature(),
        **(extra or {}),
    })
    subject = subject_line.split(":", 1)[1].strip().format_map(values)
    if not row.get("company"):
        subject = subject.replace(" at your company", "")
    return subject, body.strip().format_map(values) + "\n"


def build_message(to, subject, body, attach_resume, in_reply_to=None):
    msg = EmailMessage()
    msg["From"] = f"{config.PROFILE['name']} <{os.environ['SMTP_USER']}>"
    msg["To"] = to
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=os.environ["SMTP_USER"].split("@")[-1])
    if in_reply_to:                       # keeps the follow-up in the same thread
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = in_reply_to
    msg.set_content(body)
    if attach_resume:
        pdf = ROOT / config.RESUME_PATH
        msg.add_attachment(pdf.read_bytes(), maintype="application", subtype="pdf", filename=pdf.name)
    return msg


def smtp_connect():
    for var in ("SMTP_USER", "SMTP_PASSWORD"):
        if not os.environ.get(var):
            sys.exit(f"Missing {var}. Copy .env.example to .env and fill it in.")
    s = smtplib.SMTP(os.environ.get("SMTP_HOST", "smtp.gmail.com"), int(os.environ.get("SMTP_PORT", 587)), timeout=30)
    s.starttls()
    s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
    return s


def preview(i, to, subject, body):
    print(f"\n{'=' * 70}\n[{i}] To: {to}\nSubject: {subject}\n{'-' * 70}\n{body}")


# ---------- jobs ----------

def plan_initial(recruiters, log):
    already = {key(e) for e in log if e["kind"] == "initial"}
    jobs = []
    for r in recruiters:
        if not r.get("email"):
            continue
        if r.get("status", "").lower() in STOP_STATUSES or key(r) in already:
            continue
        track = r.get("track") or default_track()
        subject, body = render(track, r)
        jobs.append(dict(row=r, kind="initial", subject=subject, body=body, attach=True, reply_to=None))
    return jobs


def plan_followups(recruiters, log):
    by_key = {key(r): r for r in recruiters}
    followed = {key(e) for e in log if e["kind"] == "followup"}
    cutoff = datetime.now() - timedelta(days=config.FOLLOWUP_AFTER_DAYS)
    jobs = []
    for e in log:
        if e["kind"] != "initial" or key(e) in followed:
            continue
        r = by_key.get(key(e))
        if not r or r.get("status", "").lower() in STOP_STATUSES:
            continue
        if datetime.fromisoformat(e["sent_at"]) > cutoff:
            continue
        subject, body = render("followup", r, {"original_subject": e["subject"]})
        jobs.append(dict(row=r, kind="followup", subject=subject, body=body, attach=False, reply_to=e["message_id"]))
    return jobs


def run(jobs, send):
    if not jobs:
        print("Nothing to send.")
        return
    room = daily_limit() - sent_today()
    if room <= 0:
        print(f"Daily limit reached ({daily_limit()}/day). Run again tomorrow.")
        return
    jobs = jobs[:room]
    for i, j in enumerate(jobs, 1):
        preview(i, j["row"]["email"], j["subject"], j["body"])
    print(f"\n{len(jobs)} email(s) ready.")
    if not send:
        print("DRY RUN – nothing sent. Re-run with --send to send them.")
        return

    server = smtp_connect()
    sent = 0
    try:
        for i, j in enumerate(jobs, 1):
            r = j["row"]
            msg = build_message(r["email"], j["subject"], j["body"], j["attach"], j["reply_to"])
            try:
                server.send_message(msg)
            except smtplib.SMTPServerDisconnected:
                server = smtp_connect()
                server.send_message(msg)
            except smtplib.SMTPRecipientsRefused as err:
                print(f"  ✗ {r['email']} refused: {err}")
                continue
            append_log(dict(email=r["email"], company=r["company"], role=r.get("role", ""), kind=j["kind"],
                            subject=j["subject"], message_id=msg["Message-ID"],
                            sent_at=datetime.now().isoformat(timespec="seconds")))
            sent += 1
            print(f"  ✓ [{i}/{len(jobs)}] sent to {r['email']} ({r['company']})")
            if i < len(jobs):
                wait = random.randint(*config.DELAY_SECONDS)
                print(f"    waiting {wait}s…")
                time.sleep(wait)
    finally:
        server.quit()
    print(f"\nDone. {sent} sent. Logged in {LOG.name}.")


def main():
    ap = argparse.ArgumentParser(description="Send personalised emails to recruiters.")
    ap.add_argument("--send", action="store_true", help="actually send (default is a dry run)")
    ap.add_argument("--followups", action="store_true", help="handle follow-ups instead of first emails")
    ap.add_argument("--test", metavar="EMAIL", help="send one sample email to this address")
    args = ap.parse_args()

    load_env()
    ensure_templates()
    if not config.profile_complete() or not env_complete():
        sys.exit("First-time setup needed: run  recruiter-mailer  and fill in the setup screen.")
    if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
        sys.stdout.reconfigure(encoding="utf-8")

    recruiters = read_csv(RECRUITERS)
    log = read_csv(LOG)

    if args.test:
        sample = next((r for r in recruiters if r.get("email")), None)
        if not sample:
            sys.exit("Add at least one row to recruiters.csv first.")
        subject, body = render(sample.get("track") or default_track(), sample)
        server = smtp_connect()
        server.send_message(build_message(args.test, "[TEST] " + subject, body, True))
        server.quit()
        print(f"Test email sent to {args.test}. Check inbox (and spam).")
        return

    jobs = plan_followups(recruiters, log) if args.followups else plan_initial(recruiters, log)
    run(jobs, args.send)


if __name__ == "__main__":
    main()
