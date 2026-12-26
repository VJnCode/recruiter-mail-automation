"""
Reads a resume PDF and guesses profile fields (offline, no AI service needed).
Everything it returns is a suggestion: the setup screen shows it for review before saving.
"""

import re
from datetime import date

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}

SECTION_WORDS = {
    "experience": ["experience", "work experience", "professional experience", "employment",
                   "work history", "internships", "internship", "internship experience"],
    "projects": ["projects", "academic projects", "personal projects", "key projects"],
    "education": ["education", "academics", "academic background", "qualifications"],
    "skills": ["skills", "technical skills", "key skills", "core skills", "technologies", "tech stack"],
    "achievements": ["achievements", "awards", "honors", "honours", "accomplishments", "certifications",
                     "certificates", "extracurricular", "activities", "positions of responsibility"],
    "summary": ["summary", "objective", "profile", "about me", "career objective", "professional summary"],
}
SKILL_CATEGORY = re.compile(
    r"^((programming\s+)?languages?|backend|frontend|front-end|back-end|databases?|devops|cloud|tools?|"
    r"frameworks?|libraries|ai|ml|data|testing|security|technologies|others?|platforms?|web|mobile|"
    r"version control|soft skills|[/&,]|\s)+[:\-–]?\s*", re.I)
DATE_RANGE = re.compile(
    r"([A-Za-z]{3,9})\.?\s+(\d{4})\s*[–\-—to]+\s*(present|current|now|([A-Za-z]{3,9})\.?\s+(\d{4}))", re.I)
YEAR_RANGE = re.compile(r"(20\d\d|19\d\d)\s*[–\-—]\s*(20\d\d|present)", re.I)
DEGREE = re.compile(r"\b(B\.?\s?E|B\.?\s?Tech|B\.?\s?Sc|BCA|MCA|M\.?\s?Tech|M\.?\s?Sc|MBA|M\.?\s?E|"
                    r"Bachelor[^,|]*|Master[^,|]*|B\.?\s?Com|Diploma)\b", re.I)
BULLET = re.compile(r"^\s*[•●▪◦\-\*·]\s*")


def extract(pdf_path):
    from pypdf import PdfReader
    reader = PdfReader(pdf_path)
    text = "\n".join((p.extract_text() or "") for p in reader.pages)
    links = []
    for page in reader.pages:
        for annot in page.get("/Annots") or []:
            action = annot.get_object().get("/A")
            if action and action.get("/URI"):
                links.append(str(action["/URI"]))
    return text, links


def parse_resume(pdf_path):
    text, links = extract(pdf_path)
    return parse_text(text, links)


# ---------- helpers ----------

def _norm_header(line):
    return re.sub(r"[^a-z ]", "", line.lower()).strip()


def _sections(lines):
    lookup = {w: key for key, words in SECTION_WORDS.items() for w in words}
    out, current = {"_top": []}, "_top"
    for line in lines:
        h = _norm_header(line)
        if h in lookup and len(line) < 40:
            current = lookup[h]
            out.setdefault(current, [])
            continue
        out.setdefault(current, []).append(line)
    return out


def _bullets(lines):
    """Join wrapped lines into whole bullet points; non-bullet lines are kept as headings."""
    items, cur = [], None
    for line in lines:
        if BULLET.match(line):
            if cur:
                items.append(cur)
            cur = ["bullet", BULLET.sub("", line).strip()]
        elif cur and cur[0] == "bullet" and (
                line[:1].islower() or line[:1] in ")]&" or cur[1].count("(") > cur[1].count(")")
                or re.search(r"(,|&|-|\b(and|or|with|of|the|to|for|in|on|using|via))$", cur[1])):
            cur[1] += " " + line.strip()
        else:
            if cur:
                items.append(cur)
            cur = ["head", line.strip()]
    if cur:
        items.append(cur)
    return items


def _shorten(s, n=150):
    s = re.sub(r"^[A-Z][\w &/]{2,25}:\s+", "", s.strip())         # drop "Microservices: " style lead-ins
    s = re.sub(r"\s+", " ", s)
    if len(s) <= n:
        return s.rstrip(".")
    cut = s[:n]
    for sep in ("; ", ", ", " "):
        if sep in cut[n // 2:]:
            cut = cut[: cut.rfind(sep)]
            break
    if cut.count("(") > cut.count(")"):                          # don't leave a bracket open
        cut = cut[: cut.rfind("(")]
    for joiner in (" with ", " via ", " using ", " through ", " for "):  # drop a half-finished clause
        i = cut.rfind(joiner)
        if i > n // 2 and len(cut) - i < 30:
            cut = cut[:i]
            break
    return cut.rstrip(".,;( ")


def _month_index(mon, year):
    return int(year) * 12 + MONTHS.get(mon[:3].lower(), 1)


def _experience_months(exp_lines):
    spans = []
    today = date.today()
    for line in exp_lines:
        for m in DATE_RANGE.finditer(line):
            if m.group(1)[:3].lower() not in MONTHS:
                continue
            start = _month_index(m.group(1), m.group(2))
            end = _month_index(today.strftime("%b"), today.year) if m.group(4) is None \
                else _month_index(m.group(4), m.group(5))
            if end >= start:
                spans.append((start, end))
    if not spans:
        return 0
    spans.sort()
    total, (cs, ce) = 0, spans[0]
    for s, e in spans[1:]:
        if s <= ce:
            ce = max(ce, e)
        else:
            total += ce - cs + 1
            cs, ce = s, e
    return total + ce - cs + 1


def _job_titles(exp_lines):
    titles = []
    for line in exp_lines:
        if BULLET.match(line):
            continue
        m = DATE_RANGE.search(line)
        head = (line[: m.start()] if m else line).strip(" |,–-")
        head = re.sub(r"\(.*?\)", "", head).split(",")[0].strip()
        if re.search(r"\b(developer|engineer|intern|analyst|scientist|designer|consultant|associate|"
                     r"architect|lead|manager|trainee|administrator|specialist|programmer)\b", head, re.I):
            titles.append(head)
    return titles


def _skills(skill_lines):
    out = []
    for line in skill_lines:
        line = line.split(":", 1)[1] if ":" in line[:30] else SKILL_CATEGORY.sub("", line, count=1)
        for part in re.split(r",|\||•|·", line):
            part = re.sub(r"\(.*?\)", "", part).strip(" .")
            if 1 < len(part) <= 25 and part.lower() not in (s.lower() for s in out):
                out.append(part)
    return out


def _a(word):
    return ("an " if word[:1].lower() in "aeiou" else "a ") + word


def _is_stack_line(s):
    return len(re.findall(r" [·|•] |, ", s)) >= 2


def _fmt_months(m):
    if m < 12:
        return f"{m} month{'s' if m != 1 else ''}"
    y = round(m / 12, 1)
    return f"{int(y) if y == int(y) else y} year{'s' if y != 1 else ''}"


# ---------- main ----------

def parse_text(text, links=()):
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    sec = _sections(lines)
    top = sec["_top"][:8]
    result = {}

    # name: first short line without digits/@/urls
    for line in top:
        if not re.search(r"[@\d/]|http|www\.", line) and 1 < len(line.split()) <= 4:
            result["name"] = line.title() if line.isupper() else line
            break

    blob = text + "\n" + "\n".join(links)
    if m := re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", blob):
        result["email"] = m.group(0)
    if m := re.search(r"(\+?\d[\d \-]{8,14}\d)", "\n".join(top) or text):
        result["phone"] = re.sub(r"\s+", " ", m.group(1)).strip()
    for line in top[1:6]:
        if "," in line and not re.search(r"[@\d]|http|\.com|linkedin|github", line, re.I) and len(line) < 40:
            result["location"] = line
            break

    urls = [l for l in links if l.startswith("http")] + \
        ["https://" + u for u in re.findall(r"(?:www\.)?(?:linkedin\.com/in|github\.com)/[\w\-./]+", text)]
    for u in urls:
        u = u.rstrip("/.")
        if "linkedin.com/in/" in u and "linkedin" not in result:
            result["linkedin"] = u
        elif re.search(r"github\.com/[\w-]+$", u) and "github" not in result:
            result["github"] = u
    # portfolio: a link in the header area that isn't linkedin/github/email (first non-project link)
    for u in links[:6]:
        if u.startswith("http") and not re.search(r"linkedin|github|mailto|huggingface", u):
            result["portfolio"] = u.rstrip("/") + "/"
            break

    # experience level
    exp = sec.get("experience", [])
    months = _experience_months(exp)
    titles = _job_titles(exp)
    real_jobs = [t for t in titles if not re.search(r"\b(intern|trainee|apprentice)\b", t, re.I)]
    level = "experienced" if real_jobs else "fresher"
    result["level"] = level

    skills = _skills(sec.get("skills", []))
    top_skills = ", ".join(skills[:3]) if skills else ""

    # education
    edu_line, edu_year, field = "", "", ""
    for line in sec.get("education", []):
        if DEGREE.search(line):
            edu_line = line
            ys = YEAR_RANGE.search(line)
            edu_year = ys.group(2) if ys else ""
            fm = re.search(r"\bin\s+([A-Za-z &]+?)(?:,|\||$)", line)
            field = fm.group(1).strip() if fm else ""
            break
    college = ""
    if edu_line and "," in edu_line:
        college = re.split(r"\||\d", edu_line.split(",", 1)[1])[0].strip()
    still_studying = edu_year.isdigit() and int(edu_year) > date.today().year

    # headline + about
    if level == "experienced":
        title = real_jobs[0]
        result["headline"] = f"{title} skilled in {top_skills}" if top_skills else title
        result["about"] = (f"{_a(title.lower())} with {_fmt_months(months)} of experience"
                           + (f" in {top_skills}" if top_skills else ""))
    else:
        who = "student" if still_studying else "graduate"
        subject = f"{field} " if field else ""
        hl = (f"{subject}{who} skilled in {top_skills}" if top_skills else f"{subject}{who}").strip()
        result["headline"] = hl[:1].upper() + hl[1:]
        bits = _a(f"{subject}{who}") + (f" ({edu_year})" if edu_year and not still_studying else "")
        if college:
            bits += f" from {college}"
        if titles:
            bits += f" with internship experience as {_a(titles[0])}"
        result["about"] = bits + (f", skilled in {top_skills}" if top_skills else "")

    # highlights
    highlights = []
    exp_items = _bullets(exp)
    if level == "experienced":
        for kind, s in exp_items:
            if kind == "bullet":
                highlights.append(_shorten(s))
            if len(highlights) == 2:
                break
    proj_items = _bullets(sec.get("projects", []))
    name = None
    for kind, s in proj_items:
        if kind == "head" and not _is_stack_line(s):   # skip tech-stack lines
            name = re.split(r"\s+[—–\-|]\s+|\s*\[", s)[0].strip()
        elif kind == "bullet" and name:
            highlights.append(f"{name}: {_shorten(s, 120)}")
            name = None
        if len(highlights) >= 4:
            break
    if level == "fresher":
        if titles:
            for kind, s in exp_items:
                if kind == "bullet":
                    highlights.insert(0, f"Internship ({titles[0]}): {_shorten(s, 110)}")
                    break
        for kind, s in _bullets(sec.get("achievements", [])):
            if kind == "bullet" and len(highlights) < 5:
                highlights.append(_shorten(s, 120))
                break
        if edu_line and (g := re.search(r"(CGPA|GPA)[:\s]*([\d.]+)", edu_line, re.I)) and len(highlights) < 5:
            highlights.append(f"{g.group(1).upper()} {g.group(2)}" + (f" at {college}" if college else ""))
    result["highlights"] = "\n".join(highlights[:5])

    # every usable resume line, so templates for different roles can pick the best-fitting ones
    items = [_shorten(s, 170) for kind, s in exp_items if kind == "bullet"]
    name = None
    for kind, s in proj_items:
        if kind == "head" and not _is_stack_line(s):
            name = re.split(r"\s+[—–\-|]\s+|\s*\[", s)[0].strip()
        elif kind == "bullet":
            items.append(f"{name}: {_shorten(s, 150)}" if name else _shorten(s, 170))
    items += [_shorten(s, 170) for kind, s in _bullets(sec.get("achievements", [])) if kind == "bullet"]
    result["resume_items"] = [i for i in items if len(i) > 15]
    result["skills"] = skills
    return result


if __name__ == "__main__":
    import json
    import sys
    print(json.dumps(parse_resume(sys.argv[1]), indent=2, ensure_ascii=False))
