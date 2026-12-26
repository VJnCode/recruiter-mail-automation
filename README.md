# Recruiter Mail Automation

A terminal app that sends personalised cold emails to recruiters from your Gmail, one at a time or hundreds in a queue, with your resume attached. It sends one threaded follow-up to anyone who doesn't reply.

## Install
Needs Python 3.10+.

```bash
pip install recruiter-mailer
```

To get the latest unreleased code instead: `pip install git+https://github.com/VJnCode/recruiter-mail-automation.git`

Then start it from any terminal:

```bash
recruiter-mailer
```

Upgrade later with `pip install --upgrade git+https://github.com/VJnCode/recruiter-mail-automation.git`.

### First run
The app opens a **setup screen**:
1. Paste the path to your **resume PDF** and press **Read resume**. It fills in your name, contact details, links, headline, "about you" and highlights, and detects whether you're a **fresher** or **experienced**. This all happens offline. Check the boxes and edit anything.
2. Enter your **Gmail address** and a Gmail **App Password**. This is a 16-character password, not your normal one: Google Account → Security → 2-Step Verification (turn on) → App passwords.

It tests the Gmail login before saving. Everything is stored **only on your computer**, in your data folder (run `recruiter-mailer --data-dir` to see where). That's `%LOCALAPPDATA%\recruiter-mailer` on Windows, `~/Library/Application Support/recruiter-mailer` on macOS, and `~/.local/share/recruiter-mailer` on Linux. Set the `RECRUITER_MAILER_HOME` environment variable to use a different folder. Press **Ctrl+E** at any time to change your details. The Gmail login is saved as a `.env` file in that folder ([.env.example](.env.example) shows its format).

## Using the app
- **Bulk** tab: build a queue of recruiters, then send them all.
  - **Add a recruiter** form: type the email on the first line and the optional details (name, company, role, job link, personal line) on the lines below. **Enter** moves to the next box and **Shift+Enter** adds the recruiter to the queue, ready for the next one. Enter on the last box, or the button, also adds. Name and company are guessed from the address as you type (`priya.sharma@infosys.com` → Priya Sharma, Infosys).
  - **Or add many at once**: paste a list, one per line (`email`, or `email, name, company, role`; copying from Excel works), or import a `.csv`/`.txt` file.
  - Press **Start sending**: each recruiter gets their own email with a random pause between emails, up to your **daily limit**. Whatever is left stays queued for the next day. **Stop** works at any time.
- **Compose** tab: type the recruiter's email, name, company and role. Optionally add the job link and one personal line about the company (this raises reply rates a lot). The preview updates live and you can edit it before sending. Press **Ctrl+S** to send.
- **Sent** tab: history. Mark a recruiter *replied* or *rejected* to stop follow-ups.
- **Follow-ups** tab: who is due a follow-up (5 days after the first email) and a button to send them all.
- It warns you if you're about to email the same recruiter for the same role twice.

Keys: `Ctrl+S` send · `Ctrl+N` new · `Ctrl+R` reset preview · `Ctrl+E` settings · `Ctrl+Q` quit

## Fresher vs experienced
Freshers get the `fresher` template, which leads with projects, internships and achievements. Experienced people get `general`, which leads with work experience. You can switch level in settings (Ctrl+E) or pick any template per email.

## Gmail limits (important)
A free Gmail account can send about **500 emails a day**. Go over that and Google blocks sending for about 24 hours. Mass cold email can also push your messages into spam. The app defaults to **100 a day** and never goes above **450**. A few personalised emails a day get far more replies than hundreds of identical ones.

## Templates
On first run, the example templates are copied to the `templates/` folder inside your data folder, where you can edit them. Each `.txt` file there shows up in the Template dropdown, so you can add `backend.txt`, `ai.txt` and so on to pitch different projects for different roles. See [the template guide](src/recruiter_mailer/templates_example/README.md) for the placeholders.

## Command line (optional)
Put recruiters in `recruiters.csv` in your data folder (format: [recruiters.example.csv](recruiters.example.csv)), then:
```bash
recruiter-mailer-cli                    # preview only
recruiter-mailer-cli --send             # send first emails
recruiter-mailer-cli --followups --send # send due follow-ups
recruiter-mailer-cli --test me@gmail.com
```

## Development
```bash
git clone https://github.com/VJnCode/recruiter-mail-automation.git
cd recruiter-mail-automation
pip install -e .
recruiter-mailer
```

## Safety
- Daily limit (default 100, max 450) and a random pause between emails (default 20–45 s), both adjustable in the Bulk tab
- `sent_log.csv` records every email, so nobody is emailed twice by accident
- Your password, profile, resume, recruiter list and send log stay in your data folder, outside the code
