# Recruiter Mail Automation

A terminal app that sends personalised cold emails to recruiters from your Gmail, with your resume attached, and sends one threaded follow-up if they don't reply.

## Quick start
```bash
git clone https://github.com/VJnCode/recruiter-mail-automation.git
cd recruiter-mail-automation
pip install -r requirements.txt
python app.py
```
On Windows you can also just double-click **`Send Recruiter Mail.bat`**.

### First run
The app opens a **setup screen** that asks for:
- your name, contact email, phone and links (LinkedIn / GitHub / portfolio)
- a headline (used in the subject), a one-line "about you", and a few highlights (bullet points in the email)
- the path to your **resume PDF** (copied into `assets/`)
- your **Gmail address** and a Gmail **App Password**. This is a 16-character password, not your normal one: Google Account → Security → 2-Step Verification (turn on) → App passwords.

It tests the Gmail login before saving. Everything is stored **only on your computer** (`profile.json`, `.env`, `assets/`), and all of these are git-ignored. Press **Ctrl+E** at any time to change them.

## Using the app
- **Compose** tab: type the recruiter's email, name, company and role. Optionally add the job link and one personal line about the company (this raises reply rates a lot). The preview updates live and you can edit it before sending. Press **Ctrl+S** to send.
- **Sent** tab: history. Mark a recruiter *replied* or *rejected* to stop follow-ups.
- **Follow-ups** tab: who is due a follow-up (5 days after the first email) and a button to send them all.
- It warns you if you're about to email the same recruiter for the same role twice.

Keys: `Ctrl+S` send · `Ctrl+N` new · `Ctrl+R` reset preview · `Ctrl+E` settings · `Ctrl+Q` quit

## Templates
On first run, `templates_example/` is copied to `templates/` (yours to edit, not committed). Each `.txt` file there shows up in the Template dropdown, so you can add `backend.txt`, `ai.txt` and so on to pitch different projects for different roles. See [templates_example/README.md](templates_example/README.md) for the placeholders.

## Bulk sending from a CSV (optional)
Put recruiters in `recruiters.csv` (format: [recruiters.example.csv](recruiters.example.csv)), then:
```bash
python send_mails.py                    # preview only
python send_mails.py --send             # send first emails
python send_mails.py --followups --send # send due follow-ups
python send_mails.py --test me@gmail.com
```

## Safety
- Sends at most 20 emails per run, with a random 45–120 s pause between bulk sends (edit in `config.py`)
- `sent_log.csv` records every email, so nobody is emailed twice by accident
- Your password, profile, resume, recruiter list and send log are all in `.gitignore`
