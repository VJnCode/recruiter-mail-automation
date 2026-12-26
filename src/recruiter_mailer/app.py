"""
Recruiter Mailer: a full-screen terminal app.
Run:  rmail   (or recruiter-mailer)
"""

import csv
import random
import re
import shutil
import smtplib
import threading
import time
from pathlib import Path
from datetime import datetime, timedelta

from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll, Grid
from textual.screen import ModalScreen, Screen
from textual.widgets import (Button, DataTable, Footer, Header, Input, Label, ProgressBar, Select,
                             Static, TabbedContent, TabPane, TextArea)

from . import __version__, config, template_gen
from . import send_mails as sm

FIELDS = ["name", "email", "company", "role", "track", "job_link", "custom_line", "status"]


tracks = sm.tracks


def save_recruiter(row):
    rows = sm.read_csv(sm.RECRUITERS)
    if any(sm.key(r) == sm.key(row) for r in rows if r.get("email")):
        return
    new = not sm.RECRUITERS.exists()
    with open(sm.RECRUITERS, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new:
            w.writeheader()
        w.writerow({k: row.get(k, "") for k in FIELDS})


def add_recruiters(new_rows):
    """Append many recruiters at once. Returns (added, duplicates)."""
    existing = {r["email"].lower() for r in sm.read_csv(sm.RECRUITERS) if r.get("email")}
    existing |= {e["email"].lower() for e in sm.read_csv(sm.LOG)}
    fresh = []
    for r in new_rows:
        e = r["email"].lower()
        if e not in existing:
            existing.add(e)
            fresh.append(r)
    if fresh:
        new = not sm.RECRUITERS.exists()
        with open(sm.RECRUITERS, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            if new:
                w.writeheader()
            for r in fresh:
                w.writerow({k: r.get(k, "") for k in FIELDS})
    return len(fresh), len(new_rows) - len(fresh)


def parse_lines(text, role, track):
    """One recruiter per line: email | email, name | email, name, company, role (comma or tab separated)."""
    rows, bad = [], []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = [p.strip().strip('"') for p in (line.split("\t") if "\t" in line else line.split(","))]
        emails = [p for p in parts if sm.EMAIL_RE.match(p)]
        if not emails:
            if "@" in line or not re.search(r"email", line, re.I):   # skip header rows silently
                bad.append(line)
            continue
        email = emails[0]
        rest = [p for p in parts if p and p != email]
        rows.append({
            "email": email,
            "name": rest[0] if len(rest) > 0 else sm.name_from_email(email),
            "company": rest[1] if len(rest) > 1 else sm.company_from_email(email),
            "role": rest[2] if len(rest) > 2 else role,
            "track": track,
        })
    return rows, bad


def set_status(email, company, role, status):
    rows = sm.read_csv(sm.RECRUITERS)
    target = (email.lower(), company.lower(), role.lower())
    for r in rows:
        if sm.key(r) == target:
            r["status"] = status
    with open(sm.RECRUITERS, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in FIELDS})


class Confirm(ModalScreen[bool]):
    def __init__(self, question: str, yes: str = "Send"):
        super().__init__()
        self.question = question
        self.yes = yes

    def compose(self) -> ComposeResult:
        with Grid(id="dialog"):
            yield Label(self.question, id="question")
            yield Button(self.yes, variant="success", id="yes")
            yield Button("Cancel", variant="default", id="no")

    @on(Button.Pressed)
    def done(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "yes")

    def key_escape(self) -> None:
        self.dismiss(False)


def resume_data() -> dict:
    """The profile, plus every resume line and skill (read from the resume once and remembered)."""
    p = config.PROFILE
    if not p.get("resume_items") and config.RESUME_PATH and (config.ROOT / config.RESUME_PATH).exists():
        try:
            from . import resume_parser
            found = resume_parser.parse_resume(str(config.ROOT / config.RESUME_PATH))
            config.save_profile_merge({"resume_items": found.get("resume_items", []),
                                       "skills": found.get("skills", [])})
        except Exception:
            pass
    return config.PROFILE


class TemplateScreen(ModalScreen[str]):
    """Make a template from your resume for any kind of role, or edit an existing one."""

    BINDINGS = [Binding("escape", "close", "Close"), Binding("ctrl+s", "save", "Save template", priority=True)]
    CUSTOM = "gen:custom"

    def compose(self) -> ComposeResult:
        p = resume_data()
        fits = template_gen.detect_roles(p)
        opts = [(f"New: {template_gen.ROLES[r][0]}" + ("  ✓ fits your resume" if r in fits else ""), f"gen:{r}")
                for r in template_gen.ROLES]
        opts.append(("New: another role (type it below)…", self.CUSTOM))
        opts += [(f"Edit: {template_gen.label(t)}", f"edit:{t}") for t in tracks()]
        opts.append(("Edit: follow-up email", "edit:followup"))
        with Vertical(id="tpl-box") as box:
            box.border_title = "Templates"
            yield Static("Pick a role type: the app writes a template from [b]your resume[/b], choosing the "
                         "lines that fit that role best. Edit the text freely, then save.", classes="hint")
            yield Select(opts, value=f"gen:{fits[0]}" if fits else self.CUSTOM, allow_blank=False,
                         id="tpl-kind")
            with Horizontal(id="tpl-row"):
                yield self._titled(Input(placeholder="e.g. Salesforce developer", id="tpl-title"), "Role title")
                yield self._titled(Input(placeholder="e.g. salesforce, apex, crm", id="tpl-keys"),
                                   "Keywords from such job posts (optional)")
            with Horizontal(id="tpl-row2"):
                yield self._titled(Input(placeholder="e.g. salesforce", id="tpl-name"),
                                   "Save as (name in the Template list)")
                yield Button("↻ Write it again", id="tpl-gen")
            yield TextArea(id="tpl-text", soft_wrap=True)
            yield Static("Placeholders filled in per recruiter: {first_name} {company} {role} {job_ref} "
                         "{custom_line} {signature}. First line must start with Subject:", classes="hint")
            with Horizontal(id="tpl-buttons"):
                yield Button("Save template  ^S", variant="success", id="tpl-save")
                yield Button("Close", id="tpl-close")

    @staticmethod
    def _titled(box: Input, title: str) -> Input:
        box.border_title = title
        return box

    def on_mount(self) -> None:
        self.load_choice()

    @on(Select.Changed, "#tpl-kind")
    def kind_changed(self) -> None:
        self.load_choice()

    def load_choice(self) -> None:
        kind, _, name = str(self.query_one("#tpl-kind", Select).value).partition(":")
        custom = name == "custom"
        for i in ("#tpl-title", "#tpl-keys"):
            self.query_one(i, Input).display = kind == "gen"
        self.query_one("#tpl-gen", Button).display = kind == "gen"
        box = self.query_one("#tpl-name", Input)
        if kind == "edit":
            box.value, box.disabled = name, True
            self.query_one("#tpl-text", TextArea).load_text(
                (sm.TEMPLATES / f"{name}.txt").read_text(encoding="utf-8"))
            return
        box.disabled = False
        box.value = "" if custom else name
        title = self.query_one("#tpl-title", Input)
        title.placeholder = ("e.g. Salesforce developer" if custom
                             else f"optional, default: {template_gen.ROLES[name][1]}")
        self.write_template()

    @on(Button.Pressed, "#tpl-gen")
    @on(Input.Submitted, "#tpl-title, #tpl-keys")
    def write_template(self) -> None:
        kind, _, role = str(self.query_one("#tpl-kind", Select).value).partition(":")
        if kind != "gen":
            return
        title = self.query_one("#tpl-title", Input).value.strip()
        keys = self.query_one("#tpl-keys", Input).value.strip()
        if role == "custom":
            keys = ", ".join(x for x in (keys, title) if x)
            name = self.query_one("#tpl-name", Input)
            if title and not name.value.strip():
                name.value = template_gen.slug(title)
        self.query_one("#tpl-text", TextArea).load_text(
            template_gen.generate(resume_data(), role, keys, title))

    def action_save(self) -> None:
        name = template_gen.slug(self.query_one("#tpl-name", Input).value)
        text = self.query_one("#tpl-text", TextArea).text.strip() + "\n"
        if not text.lower().startswith("subject:"):
            self.notify("The first line must start with  Subject:", severity="error")
            return
        if name == "custom" and not self.query_one("#tpl-name", Input).value.strip():
            self.notify("Give the template a name first (Save as).", severity="error")
            return
        path = sm.TEMPLATES / f"{name}.txt"
        editing = str(self.query_one("#tpl-kind", Select).value).startswith("edit:")
        if path.exists() and not editing:
            def go(ok: bool | None) -> None:
                if ok:
                    self._write(path, text)
            self.app.push_screen(Confirm(f"A template called '{template_gen.label(name)}' already exists.\n"
                                         "Replace it?", yes="Replace"), go)
            return
        self._write(path, text)

    def _write(self, path: Path, text: str) -> None:
        path.write_text(text, encoding="utf-8")
        self.dismiss(path.stem)

    @on(Button.Pressed, "#tpl-save")
    def save_pressed(self) -> None:
        self.action_save()

    @on(Button.Pressed, "#tpl-close")
    def action_close(self) -> None:
        self.dismiss("")


class SetupScreen(Screen[bool]):
    """First-run / settings screen: your details, resume and Gmail login."""

    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, first_run: bool):
        super().__init__()
        self.first_run = first_run
        self.parsed = None

    def compose(self) -> ComposeResult:
        p = config.PROFILE
        yield Header()
        with VerticalScroll(id="setup"):
            yield Static("[b]Welcome! Let's set things up.[/b]  Everything here stays on this computer "
                         "and is never uploaded anywhere except the emails you send." if self.first_run
                         else "[b]Settings[/b]  Changes are saved to profile.json and .env on this computer.",
                         id="setup-intro")
            yield Static(f"Your files (profile, templates, history) live in: [b]{config.DATA_DIR}[/b]",
                         classes="hint")
            yield Static("── 1. Your resume ──", classes="section")
            yield Label("Resume PDF: full path, e.g. C:\\Users\\you\\Downloads\\resume.pdf "
                        "(tip: drag the file into this window) *")
            with Horizontal(id="resume-row"):
                yield Input(value=config.RESUME_PATH, id="p-resume")
                yield Button("Read resume", variant="primary", id="read-resume")
            yield Static("Press Read resume (or Enter) to fill in everything below from your resume. "
                         "Only empty boxes are filled. Check them before saving.", classes="hint")
            yield Static("── 2. About you (edit anything) ──", classes="section")
            yield Label("Experience level *")
            yield Select([("Fresher / student", "fresher"), ("Experienced", "experienced")],
                         value=p.get("level") or "fresher", allow_blank=False, id="p-level")
            for key, label, req in config.PROFILE_FIELDS:
                yield Label(label + (" *" if req else ""))
                yield Input(value=p.get(key, ""), id=f"p-{key}")
            yield Label("Highlights, one per line (shown as bullet points in the email) *")
            yield TextArea(p.get("highlights", ""), id="p-highlights")
            yield Static("── 3. Gmail used to send ──", classes="section")
            yield Static("Needs a 16-character App Password, not your normal password: Google Account → "
                         "Security → 2-Step Verification (turn on) → App passwords.", classes="hint")
            yield Label("Gmail address *")
            yield Input(value=sm.os.environ.get("SMTP_USER", ""), id="smtp-user")
            yield Label("App Password *")
            yield Input(value=sm.os.environ.get("SMTP_PASSWORD", ""), password=True, id="smtp-pass")
            with Horizontal(id="setup-buttons"):
                yield Button("Test login & Save", variant="success", id="setup-save")
                if not self.first_run:
                    yield Button("Cancel", id="setup-cancel")
        yield Footer()

    def action_cancel(self) -> None:
        if not self.first_run:
            self.dismiss(False)

    @on(Button.Pressed, "#setup-cancel")
    def cancel_pressed(self) -> None:
        self.action_cancel()

    def _resume_path(self) -> Path:
        raw = self.query_one("#p-resume", Input).value.strip().strip('"').strip("'").strip("& '\"")
        return Path(raw) if Path(raw).is_absolute() else config.ROOT / raw

    @on(Button.Pressed, "#read-resume")
    @on(Input.Submitted, "#p-resume")
    def read_resume(self) -> None:
        src = self._resume_path()
        if not src.is_file() or src.suffix.lower() != ".pdf":
            self.notify("Resume file not found. Paste the full path to a .pdf file.", severity="error")
            return
        try:
            from . import resume_parser
            found = resume_parser.parse_resume(str(src))
            self.parsed = found
        except Exception as err:
            self.notify(f"Couldn't read that PDF ({err}). You can fill the boxes in by hand.",
                        severity="warning", timeout=8)
            return
        filled = []
        for key, label, _ in config.PROFILE_FIELDS:
            box = self.query_one(f"#p-{key}", Input)
            if found.get(key) and not box.value.strip():
                box.value = found[key]
                filled.append(key)
        hl = self.query_one("#p-highlights", TextArea)
        if found.get("highlights") and not hl.text.strip():
            hl.load_text(found["highlights"])
            filled.append("highlights")
        if found.get("level"):
            self.query_one("#p-level", Select).value = found["level"]
        gmail = self.query_one("#smtp-user", Input)
        if not gmail.value.strip() and found.get("email", "").lower().endswith("@gmail.com"):
            gmail.value = found["email"]
        lvl = "fresher" if found.get("level") == "fresher" else "experienced"
        self.notify(f"Read your resume: filled {len(filled)} box(es), detected you as {lvl}. "
                    "Check everything, then scroll down to add your Gmail login.", timeout=8)

    @on(Button.Pressed, "#setup-save")
    def save_pressed(self) -> None:
        data = {k: self.query_one(f"#p-{k}", Input).value.strip() for k, _, _ in config.PROFILE_FIELDS}
        data["highlights"] = self.query_one("#p-highlights", TextArea).text.strip()
        missing = [label for k, label, req in config.PROFILE_FIELDS if req and not data[k]]
        if not data["highlights"]:
            missing.append("Highlights")
        data["level"] = self.query_one("#p-level", Select).value
        src = self._resume_path()
        if not src.is_file() or src.suffix.lower() != ".pdf":
            missing.append("Resume PDF (file not found or not a .pdf)")
        user = self.query_one("#smtp-user", Input).value.strip()
        pw = self.query_one("#smtp-pass", Input).value.strip()
        if "@" not in user:
            missing.append("Gmail address")
        if not pw:
            missing.append("App Password")
        if missing:
            self.notify("Please fill in: " + ", ".join(m.split(" (e.g.")[0].split(", used")[0] for m in missing),
                        severity="error", timeout=8)
            return
        self.query_one("#setup-save", Button).disabled = True
        self.notify("Testing Gmail login…")
        self.test_and_save(data, src, user, pw)

    @work(thread=True, exclusive=True)
    def test_and_save(self, data: dict, src: Path, user: str, pw: str) -> None:
        try:
            s = smtplib.SMTP(sm.os.environ.get("SMTP_HOST", "smtp.gmail.com"),
                             int(sm.os.environ.get("SMTP_PORT", 587)), timeout=30)
            s.starttls()
            s.login(user, pw)
            s.quit()
        except smtplib.SMTPAuthenticationError:
            self.app.call_from_thread(self.failed, "Gmail rejected the login. Check the address and use an "
                                                   "App Password (not your normal password).")
            return
        except Exception as err:
            self.app.call_from_thread(self.failed, f"Couldn't reach Gmail: {err}")
            return
        assets = config.ROOT / "assets"
        assets.mkdir(exist_ok=True)
        dst = assets / src.name
        if src.resolve() != dst.resolve():
            shutil.copy(src, dst)
        data["resume_path"] = f"assets/{src.name}"
        try:
            from . import resume_parser
            found = self.parsed or resume_parser.parse_resume(str(dst))
            data["resume_items"], data["skills"] = found.get("resume_items", []), found.get("skills", [])
        except Exception:
            pass
        config.save_profile_merge(data)
        sm.save_env(user, pw)
        made = template_gen.generate_missing(config.PROFILE, sm.TEMPLATES)
        if made and not config.PROFILE.get("default_track") and config.PROFILE.get("level") != "fresher":
            config.save_profile_merge({"default_track": made[0]})
        self.app.made_templates = made
        self.app.call_from_thread(self.dismiss, True)

    def failed(self, msg: str) -> None:
        self.query_one("#setup-save", Button).disabled = False
        self.notify(msg, severity="error", timeout=10)


class MailerApp(App):
    TITLE = "Recruiter Mailer"
    ENABLE_COMMAND_PALETTE = False
    CSS = """
    Screen { background: $surface; }
    #compose { height: 1fr; }
    #form { width: 46; padding: 0 1; border: round $primary; border-title-color: $primary; }
    #form Label { margin-top: 1; color: $text-muted; }
    #form Input, #form Select { margin: 0; }
    #buttons { height: auto; margin-top: 1; }
    #buttons Button { width: 1fr; margin-right: 1; }
    #preview { padding: 0 1; border: round $accent; border-title-color: $accent; }
    #subject { margin-bottom: 1; }
    #body { height: 1fr; }
    #attach { color: $text-muted; height: 1; }
    #warn { color: $warning; height: auto; }
    DataTable { height: 1fr; }
    .bar { height: auto; padding: 1 0 0 0; }
    .bar Button { margin-right: 1; }
    .hint { color: $text-muted; padding: 1 0 0 0; }
    #bulk-scroll { height: 1fr; }
    #bulk-top { height: auto; }
    #quick-add { width: 1fr; height: auto; border: round $success; border-title-color: $success;
                 padding: 0 1; }
    #quick-add Input { border-title-color: $text-muted; }
    #quick-add Input:focus { border-title-color: $accent; }
    #quick-add .pair { height: auto; }
    #quick-add .pair Input { width: 1fr; }
    #qa-bottom { height: auto; }
    #qa-hint { width: 1fr; color: $text-muted; padding: 1 0 0 0; }
    #qa-add { margin-top: 0; }
    #bulk-side { width: 50; height: auto; border: round $primary; border-title-color: $primary;
                 padding: 0 1; margin-left: 1; }
    #paste { height: 5; }
    .paste-hint { color: $text-muted; }
    #defaults-row { height: auto; }
    #defaults-row Select { width: 1fr; margin-top: 0; }
    #defaults-row Input { width: 1fr; }
    #bulk-side Button { width: 100%; }

    #file-row { height: auto; }
    #file-row Input { width: 1fr; }
    #file-row Button { width: auto; min-width: 10; }
    #queue-table { height: auto; min-height: 6; max-height: 20; margin-top: 1; }
    #bulk-controls { height: auto; padding-top: 1; }
    #bulk-controls Input { width: 12; }
    #bulk-controls Label { padding: 1 1 0 1; }
    #bulk-controls Button { margin-left: 1; }
    #bulk-status { height: auto; padding-top: 1; }
    #bulk-progress { padding-top: 1; }
    #setup { padding: 0 2; }
    #setup Label { margin-top: 1; color: $text-muted; }
    #setup .section { margin-top: 2; color: $accent; text-style: bold; }
    #setup-intro { margin-top: 1; }
    #p-highlights { height: 8; }
    #resume-row { height: auto; }
    #resume-row Input { width: 1fr; }
    #resume-row Button { margin-left: 1; }
    #setup-buttons { height: auto; margin: 2 0; }
    #setup-buttons Button { margin-right: 2; }
    #track-row { height: auto; }
    #track-row Select { width: 1fr; }
    #track-row Button { min-width: 8; width: 8; margin-left: 1; }
    TemplateScreen { align: center middle; }
    #tpl-box { width: 110; max-width: 100%; height: 90%; border: thick $accent; background: $surface;
               padding: 0 1; border-title-color: $accent; }
    #tpl-box .hint { padding: 0; }
    #tpl-row, #tpl-row2, #tpl-buttons { height: auto; }
    #tpl-row Input, #tpl-row2 Input { width: 1fr; border-title-color: $text-muted; }
    #tpl-gen { margin-left: 1; margin-top: 0; }
    #tpl-text { height: 1fr; }
    #tpl-buttons Button { margin-right: 2; }
    Confirm { align: center middle; }
    #dialog { grid-size: 2; grid-gutter: 1 2; grid-rows: 1fr 3; padding: 1 2;
              width: 64; height: 13; border: thick $accent; background: $surface; }
    #question { column-span: 2; height: 1fr; width: 1fr; content-align: center middle; }
    #dialog Button { width: 100%; }
    """
    BINDINGS = [
        Binding("ctrl+s", "send", "Send email", priority=True),
        Binding("ctrl+r", "regenerate", "Reset preview", priority=True),
        Binding("ctrl+n", "clear", "New recruiter", priority=True),
        Binding("ctrl+e", "settings", "Settings", priority=True),
        Binding("ctrl+t", "templates", "Templates", priority=True),
        Binding("ctrl+q", "quit", "Quit", priority=True),
        Binding("shift+enter", "quick_add", "Add to queue", show=False, priority=True),
    ]
    QA_ORDER = ["qa-email", "qa-name", "qa-company", "qa-role", "qa-job", "qa-line"]

    def __init__(self):
        super().__init__()
        self.body_edited = False
        self._generated_body = ""
        self.sending = False
        self.dup_warn = False
        self.due = []
        self.pending = []
        self.running = False
        self.stop_event = threading.Event()
        self.made_templates = []

    # ---------- layout ----------
    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with TabbedContent(initial="tab-compose"):
            with TabPane("✉  Compose", id="tab-compose"):
                with Horizontal(id="compose"):
                    with VerticalScroll(id="form") as form:
                        form.border_title = "Recruiter"
                        yield Label("Email *")
                        yield Input(placeholder="recruiter@company.com", id="email")
                        yield Label("Name")
                        yield Input(placeholder="Priya Sharma", id="name")
                        yield Label("Company (guessed from email if empty)")
                        yield Input(placeholder="Acme Corp", id="company")
                        yield Label("Role")
                        yield Input(placeholder="Software Developer", id="role")
                        yield Label("Template")
                        with Horizontal(id="track-row"):
                            yield Select(self.track_options(), value=sm.default_track(),
                                         allow_blank=False, id="track")
                            yield Button("✎ ^T", id="open-templates", tooltip="Make or edit templates")
                        yield Label("Job link")
                        yield Input(placeholder="https://...", id="job_link")
                        yield Label("Personal line about the company")
                        yield Input(placeholder="I admire how Acme ...", id="custom_line")
                        with Horizontal(id="buttons"):
                            yield Button("Send  ^S", variant="success", id="send")
                            yield Button("Clear  ^N", id="clear")
                    with Vertical(id="preview") as pv:
                        pv.border_title = "Preview (editable)"
                        yield Input(id="subject", placeholder="Subject")
                        yield TextArea(id="body", soft_wrap=True)
                        yield Static(f"📎 {config.RESUME_PATH}  ·  from {sm.os.environ.get('SMTP_USER', '?')}",
                                     id="attach")
                        yield Static("", id="warn")
            with TabPane("📨  Bulk", id="tab-bulk"):
              with VerticalScroll(id="bulk-scroll"):
                with Horizontal(id="bulk-top"):
                    with Vertical(id="quick-add") as qa:
                        qa.border_title = "Add a recruiter"
                        yield self._qa_input("qa-email", "Email *", "recruiter@company.com")
                        with Horizontal(classes="pair"):
                            yield self._qa_input("qa-name", "Name", "guessed from email")
                            yield self._qa_input("qa-company", "Company", "guessed from email")
                        with Horizontal(classes="pair"):
                            yield self._qa_input("qa-role", "Role", "Software Developer")
                            yield self._qa_input("qa-job", "Job link", "https://...")
                        yield self._qa_input("qa-line", "Personal line (optional)",
                                             "e.g. I've followed your team's work on ...")
                        with Horizontal(id="qa-bottom"):
                            yield Static("[b]Enter[/b] = next box   [b]Shift+Enter[/b] = add", id="qa-hint")
                            yield Button("＋ Add to queue", variant="success", id="qa-add")
                    with Vertical(id="bulk-side") as side:
                        side.border_title = "Or add many at once"
                        yield Static("One per line: [b]email[/b]  or  [b]email, name, company, role[/b]"
                                     " (Excel copy works)", classes="paste-hint")
                        yield TextArea(id="paste")
                        yield Button("Add pasted list", variant="primary", id="bulk-add")
                        with Horizontal(id="file-row"):
                            yield Input(placeholder=".csv / .txt file path", id="bulk-file")
                            yield Button("Import", id="bulk-import")
                        with Horizontal(id="defaults-row"):
                            yield Select(self.track_options("Template: "), value=sm.default_track(),
                                         allow_blank=False, id="bulk-track")
                            yield Input(placeholder="Default role: Software Developer", id="bulk-role")
                yield DataTable(id="queue-table", cursor_type="row", zebra_stripes=True)
              with Horizontal(id="bulk-controls"):
                  yield Label("Per day")
                  yield Input(str(sm.daily_limit()), id="daily-limit", restrict=r"\d*")
                  yield Label("Delay (s)")
                  yield Input(config.PROFILE.get("delay") or "-".join(map(str, config.DELAY_SECONDS)),
                              id="delay", restrict=r"[\d\-]*")
                  yield Button("▶ Start sending", variant="success", id="bulk-start")
                  yield Button("■ Stop", variant="error", id="bulk-stop", disabled=True)
                  yield Button("Remove selected", id="bulk-remove")
                  yield Button("Clear queue", id="bulk-clear")
              yield ProgressBar(id="bulk-progress", show_eta=False)
              yield Static("", id="bulk-status")
            with TabPane("📜  Sent", id="tab-sent"):
                yield DataTable(id="sent-table", cursor_type="row", zebra_stripes=True)
                with Horizontal(classes="bar"):
                    yield Button("Mark replied", variant="primary", id="mark-replied")
                    yield Button("Mark rejected", variant="warning", id="mark-rejected")
                    yield Button("Refresh", id="refresh-sent")
                yield Static("Marking a recruiter replied/rejected stops follow-ups to them.", classes="hint")
            with TabPane("⏰  Follow-ups", id="tab-follow"):
                yield DataTable(id="follow-table", cursor_type="row", zebra_stripes=True)
                with Horizontal(classes="bar"):
                    yield Button("Send all due follow-ups", variant="success", id="send-followups")
                    yield Button("Refresh", id="refresh-follow")
                yield Static(f"A follow-up becomes due {config.FOLLOWUP_AFTER_DAYS} days after the first email, "
                             "if they haven't been marked replied.", classes="hint")
        yield Footer()

    def on_mount(self) -> None:
        sm.load_env()
        self.query_one("#attach", Static).update(
            f"📎 {config.RESUME_PATH}  ·  from {sm.os.environ.get('SMTP_USER', '(no .env!)')}")
        st = self.query_one("#sent-table", DataTable)
        st.add_columns("Sent at", "Type", "Email", "Company", "Role", "Status")
        ft = self.query_one("#follow-table", DataTable)
        ft.add_columns("First sent", "Email", "Company", "Role", "Days ago")
        qt = self.query_one("#queue-table", DataTable)
        qt.add_columns("Email", "Name", "Company", "Role", "Template")
        self.refresh_tables()
        self.regenerate()
        self.query_one("#email", Input).focus()
        if not config.profile_complete() or not sm.env_complete():
            self.push_screen(SetupScreen(first_run=True), self.after_setup)

    def check_action(self, action: str, parameters) -> bool | None:
        # Main-screen shortcuts are disabled while setup or a dialog is open.
        if action in ("send", "clear", "regenerate", "settings", "quick_add", "templates") \
                and len(self.screen_stack) > 1:
            return False
        if action == "quick_add":
            f = self.focused
            return bool(f and f.id in self.QA_ORDER)
        return True

    # ---------- quick add (Bulk tab) ----------
    @staticmethod
    def _qa_input(id_: str, title: str, placeholder: str) -> Input:
        box = Input(placeholder=placeholder, id=id_)
        box.border_title = title
        return box

    @on(Input.Submitted)
    def qa_submitted(self, event: Input.Submitted) -> None:
        if event.input.id not in self.QA_ORDER:
            return
        i = self.QA_ORDER.index(event.input.id)
        if i == len(self.QA_ORDER) - 1:
            self.action_quick_add()
        else:
            self.query_one(f"#{self.QA_ORDER[i + 1]}", Input).focus()

    @on(Input.Changed, "#qa-email")
    def qa_guess(self, event: Input.Changed) -> None:
        email = event.value.strip()
        name, company = (sm.name_from_email(email), sm.company_from_email(email)) if "@" in email else ("", "")
        self.query_one("#qa-name", Input).placeholder = f"guess: {name}" if name else "e.g. Priya Sharma"
        self.query_one("#qa-company", Input).placeholder = f"guess: {company}" if company else "e.g. Infosys"
        role = self.query_one("#bulk-role", Input).value.strip() or "Software Developer"
        self.query_one("#qa-role", Input).placeholder = role

    @on(Button.Pressed, "#qa-add")
    def qa_button(self) -> None:
        self.action_quick_add()

    def action_quick_add(self) -> None:
        v = {k: self.query_one(f"#{k}", Input).value.strip() for k in self.QA_ORDER}
        email = v["qa-email"]
        if not sm.EMAIL_RE.match(email):
            self.notify("Enter a valid email address first.", severity="error")
            self.query_one("#qa-email", Input).focus()
            return
        row = {
            "email": email,
            "name": v["qa-name"] or sm.name_from_email(email),
            "company": v["qa-company"] or sm.company_from_email(email),
            "role": v["qa-role"] or self.query_one("#bulk-role", Input).value.strip() or "Software Developer",
            "job_link": v["qa-job"],
            "custom_line": v["qa-line"],
            "track": self.query_one("#bulk-track", Select).value,
        }
        added, _ = add_recruiters([row])
        if not added:
            self.notify(f"{email} is already in your queue or was already emailed.", severity="warning")
            return
        self.refresh_tables()
        for k in self.QA_ORDER:
            self.query_one(f"#{k}", Input).value = ""
        self.query_one("#qa-email", Input).focus()
        who = row["name"] or email
        self.notify(f"✓ Added {who}" + (f" ({row['company']})" if row["company"] else "")
                    + f". {len(self.pending)} in queue.", timeout=4)

    @staticmethod
    def track_options(prefix: str = ""):
        return [(prefix + template_gen.label(t), t) for t in tracks()]

    def refresh_track_choices(self, select: str | None = None) -> None:
        for sid, prefix in (("#track", ""), ("#bulk-track", "Template: ")):
            box = self.query_one(sid, Select)
            keep = select or (box.value if box.value in tracks() else sm.default_track())
            box.set_options(self.track_options(prefix))
            box.value = keep if keep in tracks() else sm.default_track()

    @on(Button.Pressed, "#open-templates")
    def templates_pressed(self) -> None:
        self.action_templates()

    def action_templates(self) -> None:
        if not isinstance(self.screen, (TemplateScreen, SetupScreen)):
            self.push_screen(TemplateScreen(), self.after_templates)

    def after_templates(self, name: str | None) -> None:
        if not name:
            return
        if name == "followup":
            self.notify("✓ Follow-up email saved.")
            return
        self.refresh_track_choices(select=name)
        self.action_regenerate()
        self.notify(f"✓ Saved template '{template_gen.label(name)}'. It's selected in Compose and Bulk.", timeout=6)

    def action_settings(self) -> None:
        if not isinstance(self.screen, SetupScreen):
            self.push_screen(SetupScreen(first_run=False), self.after_setup)

    def after_setup(self, saved: bool | None) -> None:
        if saved:
            made = [template_gen.label(t) for t in self.made_templates]
            self.made_templates = []
            self.refresh_track_choices()
            self.notify("✓ Setup saved. You're ready to send!"
                        + (f"\nMade templates from your resume for: {', '.join(made)}. "
                           "Press Ctrl+T to see, edit or add more." if made else ""), timeout=10)
            self.query_one("#attach", Static).update(
                f"📎 {config.RESUME_PATH}  ·  from {sm.os.environ.get('SMTP_USER', '?')}")
            self.action_regenerate()
            self.query_one("#email", Input).focus()

    # ---------- form -> preview ----------
    def row(self) -> dict:
        r = {f: self.query_one(f"#{f}", Input).value.strip()
             for f in ("email", "name", "company", "role", "job_link", "custom_line")}
        r["track"] = self.query_one("#track", Select).value
        r["role"] = r["role"] or "Software Developer"
        return r

    def regenerate(self) -> None:
        r = self.row()
        shown = {**r, "company": r["company"] or sm.company_from_email(r["email"]) or "[Company]"}
        subject, body = sm.render(r["track"], shown)
        self.query_one("#subject", Input).value = subject
        self._generated_body = body
        self.query_one("#body", TextArea).load_text(body)
        self.body_edited = False
        self.check_duplicate()

    def check_duplicate(self) -> None:
        r = self.row()
        warn = ""
        if r["email"] and r["company"]:
            log = sm.read_csv(sm.LOG)
            hit = [e for e in log if sm.key(e) == sm.key(r) and e["kind"] == "initial"]
            if hit:
                warn = f"⚠ Already emailed this recruiter for this role on {hit[-1]['sent_at'][:10]}."
        self.dup_warn = bool(warn)
        self.query_one("#warn", Static).update(warn)

    @on(Input.Changed)
    @on(Select.Changed, "#track")
    def form_changed(self, event) -> None:
        inp = getattr(event, "input", None)
        if inp is not None and inp.id not in ("email", "name", "company", "role", "job_link", "custom_line"):
            return
        if self.body_edited:
            self.check_duplicate()
            self.query_one("#preview").border_subtitle = "edited — ^R to reset"
        else:
            self.regenerate()

    @on(TextArea.Changed, "#body")
    def body_changed(self) -> None:
        self.body_edited = self.query_one("#body", TextArea).text != self._generated_body

    def action_regenerate(self) -> None:
        self.query_one("#preview").border_subtitle = ""
        self.regenerate()

    def action_clear(self) -> None:
        for f in ("email", "name", "company", "role", "job_link", "custom_line"):
            self.query_one(f"#{f}", Input).value = ""
        self.action_regenerate()
        self.query_one("#email", Input).focus()

    # ---------- sending ----------
    @on(Button.Pressed, "#send")
    def send_pressed(self) -> None:
        self.action_send()

    @on(Button.Pressed, "#clear")
    def clear_pressed(self) -> None:
        self.action_clear()

    def action_send(self) -> None:
        if self.sending:
            return
        r = self.row()
        if "@" not in r["email"] or "." not in r["email"].split("@")[-1]:
            self.notify("Enter a valid recruiter email.", severity="error")
            self.query_one("#email", Input).focus()
            return
        if not r["company"]:
            r["company"] = sm.company_from_email(r["email"])
        if sm.sent_today() >= sm.daily_limit():
            self.notify(f"Today's limit ({sm.daily_limit()}) is reached. Raise it in the Bulk tab, "
                        "or send tomorrow.", severity="warning")
            return
        subject = self.query_one("#subject", Input).value.strip()
        body = self.query_one("#body", TextArea).text
        if "[Company]" in subject + body:
            subject, body = sm.render(r["track"], r)
        dup = " (you've emailed them before!)" if self.dup_warn else ""

        def go(ok: bool | None) -> None:
            if ok:
                self.send_worker(r, subject, body)

        self.push_screen(Confirm(f"Send to {r['email']}\nat {r['company'] or 'their company'} with resume attached?{dup}"), go)

    @work(thread=True, exclusive=True)
    def send_worker(self, r: dict, subject: str, body: str) -> None:
        self.sending = True
        self.call_from_thread(self.notify, f"Sending to {r['email']}…")
        try:
            msg = sm.build_message(r["email"], subject, body, attach_resume=True)
            server = sm.smtp_connect()
            server.send_message(msg)
            server.quit()
        except SystemExit as err:
            self.call_from_thread(self.notify, str(err), severity="error", timeout=10)
            return
        except Exception as err:
            self.call_from_thread(self.notify, f"Failed: {err}", severity="error", timeout=10)
            return
        finally:
            self.sending = False
        sm.append_log(dict(email=r["email"], company=r["company"], role=r["role"], kind="initial",
                           subject=subject, message_id=msg["Message-ID"],
                           sent_at=datetime.now().isoformat(timespec="seconds")))
        save_recruiter(r)
        self.call_from_thread(self.after_send, r["email"])

    def after_send(self, email: str) -> None:
        self.notify(f"✓ Sent to {email}", severity="information", timeout=6)
        self.refresh_tables()
        self.action_clear()

    # ---------- tables ----------
    def refresh_tables(self) -> None:
        log = sm.read_csv(sm.LOG)
        status = {sm.key(r): r.get("status", "") for r in sm.read_csv(sm.RECRUITERS) if r.get("email")}
        st = self.query_one("#sent-table", DataTable)
        st.clear()
        for i, e in enumerate(reversed(log)):
            st.add_row(e["sent_at"].replace("T", " "), e["kind"], e["email"], e["company"], e["role"],
                       status.get(sm.key(e), "") or "waiting", key=f"{i}|{e['email']}|{e['company']}|{e['role']}")
        ft = self.query_one("#follow-table", DataTable)
        ft.clear()
        self.due = sm.plan_followups(sm.read_csv(sm.RECRUITERS), log)
        first = {sm.key(e): e["sent_at"] for e in log if e["kind"] == "initial"}
        for j in self.due:
            r = j["row"]
            sent = first.get(sm.key(r), "")
            days = (datetime.now() - datetime.fromisoformat(sent)).days if sent else "?"
            ft.add_row(sent[:10], r["email"], r["company"], r.get("role", ""), str(days))
        self.query_one(TabbedContent).get_tab("tab-follow").label = f"⏰  Follow-ups ({len(self.due)})"
        recruiters = sm.read_csv(sm.RECRUITERS)
        done = {sm.key(e) for e in log if e["kind"] == "initial"}
        self.pending = [r for r in recruiters if r.get("email") and sm.key(r) not in done
                        and r.get("status", "").lower() not in sm.STOP_STATUSES]
        qt = self.query_one("#queue-table", DataTable)
        qt.clear()
        for r in self.pending:
            qt.add_row(r["email"], r.get("name", ""), r.get("company", "") or "—", r.get("role", ""),
                       r.get("track", "") or sm.default_track(), key=r["email"].lower())
        self.query_one(TabbedContent).get_tab("tab-bulk").label = f"📨  Bulk ({len(self.pending)})"
        self.update_bulk_status(log)

    def update_bulk_status(self, log=None, extra: str = "") -> None:
        today, limit = sm.sent_today(log), sm.daily_limit()
        room = max(limit - today, 0)
        n = min(len(self.pending), room)
        lo, hi = self.delay_range()
        mins = max(1, round(n * (lo + hi) / 2 / 60))
        msg = (f"Queue: [b]{len(self.pending)}[/b] waiting · sent today: [b]{today}/{limit}[/b]")
        if self.pending and not self.running:
            msg += (f" · next run sends {n} (about {mins} min, keep the app open)" if n
                    else " · daily limit reached, the rest go out tomorrow")
            if len(self.pending) > n > 0:
                msg += f"; {len(self.pending) - n} wait for tomorrow"
        self.query_one("#bulk-status", Static).update(msg + (f"\n{extra}" if extra else ""))

    @on(Button.Pressed, "#refresh-sent")
    @on(Button.Pressed, "#refresh-follow")
    def refresh_pressed(self) -> None:
        self.refresh_tables()
        self.notify("Refreshed.")

    @on(Button.Pressed, "#mark-replied")
    @on(Button.Pressed, "#mark-rejected")
    def mark(self, event: Button.Pressed) -> None:
        st = self.query_one("#sent-table", DataTable)
        if st.row_count == 0:
            return
        row_key = st.coordinate_to_cell_key(st.cursor_coordinate).row_key.value
        _, email, company, role = row_key.split("|", 3)
        new = "replied" if event.button.id == "mark-replied" else "rejected"
        set_status(email, company, role, new)
        self.refresh_tables()
        self.notify(f"{email} marked {new}.")

    # ---------- bulk ----------
    def delay_range(self) -> tuple[int, int]:
        try:
            raw = self.query_one("#delay", Input).value
        except Exception:
            raw = config.PROFILE.get("delay") or ""
        nums = [int(x) for x in re.findall(r"\d+", raw)]
        if not nums:
            return config.DELAY_SECONDS
        lo, hi = nums[0], nums[1] if len(nums) > 1 else nums[0]
        return max(5, min(lo, hi)), max(5, lo, hi)

    @on(Input.Changed, "#daily-limit")
    @on(Input.Changed, "#delay")
    def bulk_settings_changed(self) -> None:
        val = self.query_one("#daily-limit", Input).value
        if val.isdigit() and int(val) > 0:
            lim = min(int(val), config.GMAIL_HARD_LIMIT)
            lo, hi = self.delay_range()
            config.save_profile_merge({"daily_limit": lim, "delay": f"{lo}-{hi}"})
            if int(val) > config.GMAIL_HARD_LIMIT:
                self.notify(f"Capped at {config.GMAIL_HARD_LIMIT}/day; Gmail locks accounts that send more.",
                            severity="warning")
        self.update_bulk_status()

    def _add_rows(self, rows, bad) -> None:
        added, dups = add_recruiters(rows)
        self.refresh_tables()
        msg = f"Added {added} to the queue."
        if dups:
            msg += f" Skipped {dups} already in your list or already emailed."
        if bad:
            msg += f" {len(bad)} line(s) had no valid email, e.g. {bad[0][:40]!r}."
        self.notify(msg, severity="warning" if bad else "information", timeout=8)

    @on(Button.Pressed, "#bulk-add")
    def bulk_add(self) -> None:
        area = self.query_one("#paste", TextArea)
        role = self.query_one("#bulk-role", Input).value.strip() or "Software Developer"
        rows, bad = parse_lines(area.text, role, self.query_one("#bulk-track", Select).value)
        if not rows and not bad:
            self.notify("Paste some email addresses first.", severity="warning")
            return
        self._add_rows(rows, bad)
        if rows:
            area.load_text("")

    @on(Button.Pressed, "#bulk-import")
    @on(Input.Submitted, "#bulk-file")
    def bulk_import(self) -> None:
        raw = self.query_one("#bulk-file", Input).value.strip().strip("& ").strip('"').strip("'")
        path = Path(raw)
        if not raw or not path.is_file():
            self.notify("File not found. Paste the full path to a .csv or .txt file "
                        "(in Excel: File → Save As → CSV).", severity="error")
            return
        role = self.query_one("#bulk-role", Input).value.strip() or "Software Developer"
        track = self.query_one("#bulk-track", Select).value
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        first = text.splitlines()[0].lower() if text.strip() else ""
        if "email" in first and "@" not in first:          # CSV with a header row
            rows = []
            for r in csv.DictReader(text.splitlines()):
                r = {k.strip().lower(): (v or "").strip() for k, v in r.items() if k}
                email = r.get("email") or r.get("email address") or r.get("e-mail") or ""
                if not sm.EMAIL_RE.match(email):
                    continue
                rows.append({"email": email, "name": r.get("name") or sm.name_from_email(email),
                             "company": r.get("company") or sm.company_from_email(email),
                             "role": r.get("role") or role, "track": r.get("track") or track,
                             "job_link": r.get("job_link", ""), "custom_line": r.get("custom_line", "")})
            self._add_rows(rows, [])
        else:
            self._add_rows(*parse_lines(text, role, track))

    @on(Button.Pressed, "#bulk-remove")
    def bulk_remove(self) -> None:
        qt = self.query_one("#queue-table", DataTable)
        if not qt.row_count or self.running:
            return
        email = qt.coordinate_to_cell_key(qt.cursor_coordinate).row_key.value
        r = next(r for r in self.pending if r["email"].lower() == email)
        set_status(r["email"], r.get("company", ""), r.get("role", ""), "skip")
        self.refresh_tables()
        self.notify(f"Removed {r['email']} from the queue.")

    @on(Button.Pressed, "#bulk-clear")
    def bulk_clear(self) -> None:
        if not self.pending or self.running:
            return

        def go(ok: bool | None) -> None:
            if ok:
                for r in self.pending:
                    set_status(r["email"], r.get("company", ""), r.get("role", ""), "skip")
                self.refresh_tables()
                self.notify("Queue cleared.")

        self.push_screen(Confirm(f"Remove all {len(self.pending)} waiting recruiter(s) from the queue?",
                                 yes="Remove"), go)

    @on(Button.Pressed, "#bulk-start")
    def bulk_start(self) -> None:
        if self.running:
            return
        if not self.pending:
            self.notify("The queue is empty. Paste or import some emails first.", severity="warning")
            return
        room = sm.daily_limit() - sm.sent_today()
        if room <= 0:
            self.notify(f"Today's limit ({sm.daily_limit()}) is reached. The queue will be here tomorrow.",
                        severity="warning")
            return
        jobs = sm.plan_initial(sm.read_csv(sm.RECRUITERS), sm.read_csv(sm.LOG))[:room]
        lo, hi = self.delay_range()
        mins = max(1, round(len(jobs) * (lo + hi) / 2 / 60))
        later = len(self.pending) - len(jobs)

        def go(ok: bool | None) -> None:
            if ok:
                self.run_queue(jobs, "email")

        self.push_screen(Confirm(
            f"Send {len(jobs)} email(s) now, each with your resume?\n"
            f"About {mins} min ({lo}-{hi}s between emails). Keep the app open."
            + (f"\n{later} more will wait for tomorrow (daily limit)." if later > 0 else "")), go)

    @on(Button.Pressed, "#bulk-stop")
    def bulk_stop(self) -> None:
        self.stop_event.set()
        self.notify("Stopping…")

    @on(Button.Pressed, "#send-followups")
    def followups_pressed(self) -> None:
        if self.running:
            self.notify("A bulk send is already running.", severity="warning")
            return
        if not self.due:
            self.notify("No follow-ups due.")
            return
        room = sm.daily_limit() - sm.sent_today()
        jobs = self.due[:max(room, 0)]
        if not jobs:
            self.notify("Today's daily limit is reached. Try again tomorrow.", severity="warning")
            return

        def go(ok: bool | None) -> None:
            if ok:
                self.query_one(TabbedContent).active = "tab-bulk"
                self.run_queue(jobs, "follow-up")

        self.push_screen(Confirm(f"Send {len(jobs)} follow-up email(s)?\n"
                                 "Progress shows on the Bulk tab."), go)

    def _set_running(self, running: bool) -> None:
        self.running = running
        self.query_one("#bulk-start", Button).disabled = running
        self.query_one("#bulk-stop", Button).disabled = not running
        self.query_one("#send-followups", Button).disabled = running

    def _progress(self, done: int, total: int, text: str) -> None:
        self.query_one("#bulk-progress", ProgressBar).update(total=total, progress=done)
        self.refresh_tables()
        self.update_bulk_status(extra=text)

    @work(thread=True, exclusive=True, group="runner")
    def run_queue(self, jobs: list, what: str) -> None:
        ui = self.call_from_thread
        self.stop_event.clear()
        ui(self._set_running, True)
        server, sent, failed, total, reason = None, 0, 0, len(jobs), ""
        lo, hi = self.delay_range()
        try:
            for i, j in enumerate(jobs):
                if self.stop_event.is_set():
                    reason = "Stopped by you."
                    break
                if sm.sent_today() >= sm.daily_limit():
                    reason = "Daily limit reached. Press Start again tomorrow."
                    break
                r = j["row"]
                ui(self._progress, i, total, f"Sending {i + 1}/{total} to {r['email']}…")
                msg = sm.build_message(r["email"], j["subject"], j["body"], j["attach"], j["reply_to"])
                try:
                    if server is None:
                        server = sm.smtp_connect()
                    try:
                        server.send_message(msg)
                    except smtplib.SMTPServerDisconnected:
                        server = sm.smtp_connect()
                        server.send_message(msg)
                except smtplib.SMTPRecipientsRefused:
                    set_status(r["email"], r.get("company", ""), r.get("role", ""), "failed")
                    failed += 1
                    continue
                except (smtplib.SMTPDataError, smtplib.SMTPSenderRefused) as err:
                    text = str(err).lower()
                    if "5.4.5" in text or "limit" in text or "quota" in text:
                        reason = "Gmail says today's sending limit is used up. The rest stay queued for tomorrow."
                        break
                    set_status(r["email"], r.get("company", ""), r.get("role", ""), "failed")
                    failed += 1
                    continue
                except SystemExit as err:
                    reason = str(err)
                    break
                except Exception as err:
                    reason = f"Stopped: {err}. Check your internet, then press Start to continue."
                    break
                sm.append_log(dict(email=r["email"], company=r.get("company", ""), role=r.get("role", ""),
                                   kind="initial" if what == "email" else "followup", subject=j["subject"],
                                   message_id=msg["Message-ID"],
                                   sent_at=datetime.now().isoformat(timespec="seconds")))
                sent += 1
                if i < total - 1:
                    wait = random.randint(lo, hi)
                    ui(self._progress, i + 1, total, f"✓ {sent} sent. Next in {wait}s…")
                    if self.stop_event.wait(wait):
                        reason = "Stopped by you."
                        break
        finally:
            if server:
                try:
                    server.quit()
                except Exception:
                    pass
            summary = f"Done: {sent} {what}(s) sent" + (f", {failed} failed (bad address)" if failed else "") + "."
            full = summary + (" " + reason if reason else "")
            ui(self._set_running, False)
            ui(self._progress, sent + failed, total, full)
            ui(self.notify, full, timeout=12,
               severity="warning" if reason and "Stopped by you" not in reason else "information")

    def action_quit(self) -> None:
        self.stop_event.set()
        self.exit()


def main() -> None:
    import argparse
    ap = argparse.ArgumentParser(prog="recruiter-mailer",
                                 description="Send personalised emails to recruiters from your terminal.")
    ap.add_argument("--version", action="version", version=f"rmail (recruiter-mailer) {__version__}")
    ap.add_argument("--data-dir", action="store_true",
                    help="print the folder where your profile, templates and logs are stored")
    args = ap.parse_args()
    if args.data_dir:
        print(config.DATA_DIR)
        return
    sm.load_env()
    sm.ensure_templates()
    MailerApp().run()


if __name__ == "__main__":
    main()
