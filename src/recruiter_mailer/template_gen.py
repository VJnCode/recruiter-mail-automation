"""
Builds email templates from the user's own resume (offline, no AI service needed).

It works out which kinds of roles a resume fits (backend, data, AI/ML, ...) by counting
matching skills and resume lines, then writes one template per role type using the
resume lines that best fit that role. Templates are plain text and the user can edit them.
"""

import re

# key: (label shown in the app, title used in the subject, keywords)
ROLES = {
    "backend": ("Backend developer", "Backend developer", [
        "java", "spring", "spring boot", "node", "node.js", "express", "fastapi", "django", "flask", "rest",
        "api", "apis", "microservice", "microservices", "mysql", "postgresql", "postgres", "mongodb", "redis",
        "kafka", "rabbitmq", "golang", "go", ".net", "c#", "php", "laravel", "graphql", "backend", "server"]),
    "frontend": ("Frontend developer", "Frontend developer", [
        "react", "next.js", "nextjs", "angular", "vue", "javascript", "typescript", "html", "css", "tailwind",
        "redux", "frontend", "front-end", "ui", "ux", "figma", "vite", "web app", "responsive"]),
    "fullstack": ("Full-stack developer", "Full-stack developer", []),  # backend + frontend together
    "data": ("Data analyst / data roles", "Data analyst", [
        "sql", "excel", "power bi", "tableau", "pandas", "numpy", "statistics", "analytics", "analysis",
        "dashboard", "dashboards", "visualization", "visualisation", "etl", "data", "dataset", "looker",
        "r", "spark", "bigquery", "insights", "reporting", "matplotlib", "seaborn", "data cleaning"]),
    "ai": ("AI / ML engineer", "AI/ML engineer", [
        "machine learning", "ml", "deep learning", "pytorch", "tensorflow", "keras", "scikit-learn", "sklearn",
        "nlp", "llm", "llms", "rag", "langchain", "computer vision", "model", "neural", "transformer",
        "transformers", "hugging face", "openai", "gemini", "classifier", "transfer learning", "ai", "genai"]),
    "devops": ("DevOps / cloud engineer", "DevOps/cloud engineer", [
        "docker", "kubernetes", "aws", "azure", "gcp", "ci/cd", "jenkins", "terraform", "ansible", "linux",
        "github actions", "eks", "helm", "monitoring", "prometheus", "grafana", "deployed", "deployment",
        "cloud", "devops", "nginx"]),
    "mobile": ("Mobile developer", "Mobile developer", [
        "android", "kotlin", "swift", "ios", "flutter", "react native", "dart", "jetpack", "mobile"]),
    "qa": ("QA / test engineer", "QA/test engineer", [
        "selenium", "testing", "test", "tests", "qa", "cypress", "junit", "pytest", "automation testing",
        "postman", "playwright", "test cases", "bug", "defects"]),
}
MIN_SCORE = 4          # a role type needs at least this much evidence in the resume
MAX_AUTO = 4           # templates made automatically at setup


def _hits(text, keywords):
    t = " " + text.lower() + " "
    return sum(1 for k in keywords if re.search(r"(?<![\w.])" + re.escape(k) + r"(?![\w])", t))


def _pool(profile):
    items = profile.get("resume_items") or [l for l in (profile.get("highlights") or "").splitlines() if l.strip()]
    skills = profile.get("skills") or []
    return [i.strip() for i in items if i.strip()], [s.strip() for s in skills if s.strip()]


def keywords_for(role, extra=""):
    words = list(ROLES.get(role, ("", "", []))[2])
    if role == "fullstack":
        words = ROLES["backend"][2] + ROLES["frontend"][2]
    words += [w.strip().lower() for w in re.split(r"[,;]", extra or "") if w.strip()]
    return words


def score(profile, role):
    items, skills = _pool(profile)
    kw = keywords_for(role)
    return 2 * sum(_hits(s, kw) > 0 for s in skills) + sum(min(_hits(i, kw), 2) for i in items)


def detect_roles(profile):
    """Role types this resume fits best, strongest first."""
    scores = {r: score(profile, r) for r in ROLES if r != "fullstack"}
    if scores["backend"] >= MIN_SCORE and scores["frontend"] >= MIN_SCORE:
        scores["fullstack"] = min(scores["backend"], scores["frontend"]) + 1
    picked = [r for r, s in sorted(scores.items(), key=lambda kv: -kv[1]) if s >= MIN_SCORE]
    return picked[:MAX_AUTO]


def _join(words):
    words = list(words)
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " & " + words[-1]


def _esc(s):
    return s.replace("{", "{{").replace("}", "}}")


def generate(profile, role, extra_keywords="", title=""):
    """Return the text of a template for this role type ('custom' uses only extra_keywords)."""
    items, skills = _pool(profile)
    kw = keywords_for(role, extra_keywords)
    title = title or (ROLES[role][1] if role in ROLES else "")

    ranked = sorted(((_hits(i, kw), n, i) for n, i in enumerate(items)), key=lambda t: (-t[0], t[1]))
    chosen = [i for h, _, i in ranked if h > 0][:3]
    if not chosen:                                           # nothing matched: use the resume's first lines
        chosen = items[:2]
    rel_skills = [s for s in skills if _hits(s, kw)][:5]

    fresher = profile.get("level") == "fresher"
    if rel_skills:
        who = ("Aspiring " + title[:1].lower() + title[1:]) if fresher and title else \
            (title or ("Graduate" if fresher else "Developer"))
        subject_tail = _esc(f"{who} with {_join(rel_skills[:3])} {'skills' if fresher else 'experience'}")
    else:
        subject_tail = "{headline}"

    lines = [f"Subject: {{role}} at {{company}} – {subject_tail}", "",
             "Hi {first_name},", "",
             "I'm {name}, {about}. I came across the {role} opening at {company}{job_ref} and would love "
             "to be considered.", "",
             "Relevant to this role:"]
    lines += [f"- {_esc(i)}" for i in chosen] or ["{highlights}"]
    if rel_skills:
        lines += ["", f"Skills I'd bring: {_esc(_join(rel_skills))}."]
    lines += ["{custom_line}",
              "My resume is attached. Would you be open to a short call this week?", "",
              "Best regards,", "{signature}", ""]
    return "\n".join(lines)


SHORT = {"backend": "Backend", "frontend": "Frontend", "fullstack": "Full-stack", "data": "Data",
         "ai": "AI / ML", "devops": "DevOps / Cloud", "mobile": "Mobile", "qa": "QA / Testing",
         "general": "General", "fresher": "Fresher"}


def label(name):
    """How a template file name is shown in the app."""
    return SHORT.get(name, name.replace("-", " ").replace("_", " ").capitalize())


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:30] or "custom"


def generate_missing(profile, templates_dir):
    """At setup: write a template for each role type the resume fits, never overwriting one that exists."""
    templates_dir.mkdir(exist_ok=True)
    made = []
    for role in detect_roles(profile):
        path = templates_dir / f"{role}.txt"
        if not path.exists():
            path.write_text(generate(profile, role), encoding="utf-8")
            made.append(role)
    return made
