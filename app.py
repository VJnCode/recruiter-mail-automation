"""
Recruiter Mailer — a full-screen terminal app.
Run:  python app.py      (or double-click "Send Recruiter Mail.bat")
"""

import csv
import shutil
import smtplib
from pathlib import Path
from datetime import datetime, timedelta

from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll, Grid
from textual.screen import ModalScreen, Screen
from textual.widgets import (Button, DataTable, Footer, Header, Input, Label, Select,
                             Static, TabbedContent, TabPane, TextArea)

import config
import send_mails as sm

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
    def __init__(self, question: str):
        super().__init__()
        self.question = question

    def compose(self) -> ComposeResult:
        with Grid(id="dialog"):
            yield Label(self.question, id="question")
            yield Button("Send", variant="success", id="yes")
            yield Button("Cancel", variant="default", id="no")

    @on(Button.Pressed)
    def done(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "yes")

    def key_escape(self) -> None:
        self.dismiss(False)


class SetupScreen(Screen[bool]):
    """First-run / settings screen: your details, resume and Gmail login."""

    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, first_run: bool):
        super().__init__()
        self.first_run = first_run

    def compose(self) -> ComposeResult:
        p = config.PROFILE
        yield Header()
        with VerticalScroll(id="setup"):
            yield Static("[b]Welcome! Let's set things up.[/b]  Everything here stays on this computer "
                         "(profile.json and .env), and none of it is committed to git." if self.first_run
                         else "[b]Settings[/b]  Changes are saved to profile.json and .env on this computer.",
                         id="setup-intro")
            yield Static("── About you ──", classes="section")
            for key, label, req in config.PROFILE_FIELDS:
                yield Label(label + (" *" if req else ""))
                yield Input(value=p.get(key, ""), id=f"p-{key}")
            yield Label("Highlights, one per line (shown as bullet points in the email) *")
            yield TextArea(p.get("highlights", ""), id="p-highlights")
            yield Label("Resume PDF: full path, e.g. C:\\Users\\you\\Downloads\\resume.pdf *")
            yield Input(value=config.RESUME_PATH, id="p-resume")
            yield Static("── Gmail used to send ──", classes="section")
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

    @on(Button.Pressed, "#setup-save")
    def save_pressed(self) -> None:
        data = {k: self.query_one(f"#p-{k}", Input).value.strip() for k, _, _ in config.PROFILE_FIELDS}
        data["highlights"] = self.query_one("#p-highlights", TextArea).text.strip()
        missing = [label for k, label, req in config.PROFILE_FIELDS if req and not data[k]]
        if not data["highlights"]:
            missing.append("Highlights")
        resume = self.query_one("#p-resume", Input).value.strip().strip('"').strip("'")
        src = Path(resume) if Path(resume).is_absolute() else config.ROOT / resume
        if not resume or not src.is_file() or src.suffix.lower() != ".pdf":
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
        config.save_profile(data)
        sm.save_env(user, pw)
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
    #setup { padding: 0 2; }
    #setup Label { margin-top: 1; color: $text-muted; }
    #setup .section { margin-top: 2; color: $accent; text-style: bold; }
    #setup-intro { margin-top: 1; }
    #p-highlights { height: 8; }
    #setup-buttons { height: auto; margin: 2 0; }
    #setup-buttons Button { margin-right: 2; }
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
        Binding("ctrl+q", "quit", "Quit", priority=True),
    ]

    def __init__(self):
        super().__init__()
        self.body_edited = False
        self._generated_body = ""
        self.sending = False
        self.dup_warn = False
        self.due = []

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
                        yield Label("Company *")
                        yield Input(placeholder="Acme Corp", id="company")
                        yield Label("Role")
                        yield Input(placeholder="Software Developer", id="role")
                        yield Label("Template")
                        yield Select([(t.capitalize(), t) for t in tracks()], value=sm.default_track(),
                                     allow_blank=False, id="track")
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
        self.refresh_tables()
        self.regenerate()
        self.query_one("#email", Input).focus()
        if not config.profile_complete() or not sm.env_complete():
            self.push_screen(SetupScreen(first_run=True), self.after_setup)

    def check_action(self, action: str, parameters) -> bool | None:
        # Main-screen shortcuts are disabled while setup or a dialog is open.
        if action in ("send", "clear", "regenerate", "settings") and len(self.screen_stack) > 1:
            return False
        return True

    def action_settings(self) -> None:
        if not isinstance(self.screen, SetupScreen):
            self.push_screen(SetupScreen(first_run=False), self.after_setup)

    def after_setup(self, saved: bool | None) -> None:
        if saved:
            self.notify("✓ Setup saved. You're ready to send!", timeout=6)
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
        shown = {**r, "company": r["company"] or "[Company]"}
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
        if getattr(event, "input", None) is not None and event.input.id == "subject":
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
            self.notify("Company is required.", severity="error")
            self.query_one("#company", Input).focus()
            return
        subject = self.query_one("#subject", Input).value.strip()
        body = self.query_one("#body", TextArea).text
        if "[Company]" in subject + body:
            self.regenerate()
            subject = self.query_one("#subject", Input).value.strip()
            body = self.query_one("#body", TextArea).text
        dup = " (you've emailed them before!)" if self.dup_warn else ""

        def go(ok: bool | None) -> None:
            if ok:
                self.send_worker(r, subject, body)

        self.push_screen(Confirm(f"Send to {r['email']}\nat {r['company']} with resume attached?{dup}"), go)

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

    @on(Button.Pressed, "#send-followups")
    def followups_pressed(self) -> None:
        if not self.due:
            self.notify("No follow-ups due.")
            return
        n = min(len(self.due), config.MAX_EMAILS_PER_RUN)

        def go(ok: bool | None) -> None:
            if ok:
                self.followup_worker(self.due[:n])

        self.push_screen(Confirm(f"Send {n} follow-up email(s)?\n(short pause between each)"), go)

    @work(thread=True, exclusive=True)
    def followup_worker(self, jobs: list) -> None:
        import random, time
        try:
            server = sm.smtp_connect()
        except BaseException as err:
            self.call_from_thread(self.notify, f"Login failed: {err}", severity="error")
            return
        sent = 0
        for i, j in enumerate(jobs):
            r = j["row"]
            msg = sm.build_message(r["email"], j["subject"], j["body"], False, j["reply_to"])
            try:
                server.send_message(msg)
            except Exception as err:
                self.call_from_thread(self.notify, f"✗ {r['email']}: {err}", severity="error")
                continue
            sm.append_log(dict(email=r["email"], company=r["company"], role=r.get("role", ""), kind="followup",
                               subject=j["subject"], message_id=msg["Message-ID"],
                               sent_at=datetime.now().isoformat(timespec="seconds")))
            sent += 1
            self.call_from_thread(self.notify, f"✓ Follow-up {sent}/{len(jobs)} sent to {r['email']}")
            self.call_from_thread(self.refresh_tables)
            if i < len(jobs) - 1:
                time.sleep(random.randint(*config.DELAY_SECONDS))
        server.quit()
        self.call_from_thread(self.notify, f"Done: {sent} follow-up(s) sent.", timeout=8)


if __name__ == "__main__":
    sm.load_env()
    sm.ensure_templates()
    MailerApp().run()
