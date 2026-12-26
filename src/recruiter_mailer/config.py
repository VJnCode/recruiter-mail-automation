"""Sending rules + loading of your personal profile.

Your personal details live in profile.json (created by the app's setup screen, never committed).
Your Gmail login lives in .env (also created by the setup screen, never committed).
"""

import json
import os
from pathlib import Path

from platformdirs import user_data_dir

PKG_DIR = Path(__file__).resolve().parent
# All personal data (profile, .env, resume, templates, logs) lives here, never inside the package.
DATA_DIR = Path(os.environ.get("RECRUITER_MAILER_HOME") or user_data_dir("recruiter-mailer", appauthor=False))
DATA_DIR.mkdir(parents=True, exist_ok=True)
ROOT = DATA_DIR
PROFILE_FILE = ROOT / "profile.json"

PROFILE_FIELDS = [
    # key, label, required
    ("name", "Your full name", True),
    ("email", "Your contact email (shown in signature)", True),
    ("phone", "Phone", False),
    ("location", "City", False),
    ("linkedin", "LinkedIn URL", False),
    ("github", "GitHub URL", False),
    ("portfolio", "Portfolio URL", False),
    ("headline", "Headline, used in subject (e.g. Java/Spring Boot developer)", True),
    ("about", "About you, one line (e.g. a backend developer with 1 year at XYZ)", True),
]

PROFILE: dict = {}
RESUME_PATH = ""


def load_profile() -> dict:
    global RESUME_PATH
    data = {}
    if PROFILE_FILE.exists():
        data = json.loads(PROFILE_FILE.read_text(encoding="utf-8"))
    PROFILE.clear()
    PROFILE.update(data)
    RESUME_PATH = PROFILE.get("resume_path", "")
    return PROFILE


def save_profile(data: dict) -> None:
    PROFILE_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    load_profile()


def profile_complete() -> bool:
    return all(PROFILE.get(k) for k, _, req in PROFILE_FIELDS if req) and \
        bool(RESUME_PATH) and (ROOT / RESUME_PATH).exists()


load_profile()

# Template used when none is chosen (falls back to the first one found in templates/).
DEFAULT_TRACK = "general"

def save_profile_merge(data: dict) -> None:
    """Save, keeping keys the setup screen doesn't show (default_track, daily_limit, ...)."""
    save_profile({**PROFILE, **data})


# Safety limits (daily limit and delay can also be changed in the app's Bulk tab).
DAILY_LIMIT = 100                # default emails per day; Gmail itself blocks you around 500/day
GMAIL_HARD_LIMIT = 450           # the app never goes above this
DELAY_SECONDS = (20, 45)         # random pause between bulk sends, looks human, avoids spam flags
FOLLOWUP_AFTER_DAYS = 5          # send one follow-up if no reply after this many days
