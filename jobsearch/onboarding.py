"""First-launch setup: what each step asks, which answers are required, autofill from the resume text, and the
starter searches made from the fields you pick. The web app's /welcome pages only call into this.

Required (the few things matching and emails can't work without): a resume (or "I don't have one yet"), your name,
email, city + state, student level, graduation year, and at least one field you're looking for.
Everything else is optional and can be filled in later in Settings > Profile."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from .filters import SearchSpec
from .student import AREA_PRESETS, LEVELS, US_STATES

STEPS = [
    ("resume", "Start with your resume"),
    ("you", "Tell us who you are"),
    ("school", "Where you study"),
    ("links", "Your links and a short about-you"),
    ("looking", "What you're looking for"),
]


# --- autofill from resume text (plain code, no AI) ------------------------------------------------------------------
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(r"(?:\+?1[\s.-]?)?\(?\b(\d{3})\)?[\s.-]?(\d{3})[\s.-]?(\d{4})\b")
_LINKEDIN = re.compile(r"(?:https?://)?(?:[a-z]{2,3}\.)?linkedin\.com/in/[\w%-]+/?", re.I)
_GITHUB = re.compile(r"(?:https?://)?(?:www\.)?github\.com/[\w-]+/?(?![\w/])", re.I)
_URL = re.compile(r"(?:https?://)?(?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|dev|io|me|net|org|site|app|xyz|page)(?:/[\w./-]*)?", re.I)
_SCHOOL = re.compile(r"^.{0,80}\b(?:high school|university|college|academy|institute|school of)\b.{0,80}$", re.I | re.M)
_GRAD = re.compile(r"(?:class of\s*|graduat(?:ion|ing|e)[^0-9\n]{0,25}|expected[^0-9\n]{0,25})((?:19|20)\d\d)", re.I)
_CITY_ST = re.compile(r"\b([A-Z][a-zA-Z.'-]+(?: [A-Z][a-zA-Z.'-]+){0,2}),\s*([A-Z]{2})\b")
_NOT_NAME = re.compile(r"\b(?:resume|curriculum|vitae|cv|summary|objective|education|experience|skills|profile|contact)\b", re.I)


def autofill(text: str) -> dict:
    """Profile fields found in a resume's text. Only what's clearly there; nothing is guessed."""
    text = text or ""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    out: dict = {}
    for ln in lines[:6]:
        words = ln.split()
        if 2 <= len(words) <= 4 and all(re.fullmatch(r"[A-Za-z][A-Za-z.'-]*", w) for w in words) and not _NOT_NAME.search(ln):
            out["name"] = " ".join(w if any(c.islower() for c in w) else w.title() for w in words)
            break
    if m := _EMAIL.search(text):
        out["email"] = m.group(0).rstrip(".")
    if m := _PHONE.search(text):
        out["phone"] = f"({m.group(1)}) {m.group(2)}-{m.group(3)}"
    if m := _LINKEDIN.search(text):
        out["linkedin_url"] = m.group(0).rstrip("/")
    if m := _GITHUB.search(text):
        out["github_url"] = m.group(0).rstrip("/")
    taken = {out.get("email", "").split("@")[-1].lower()}
    for m in _URL.finditer(text):
        url = m.group(0)
        if re.search(r"linkedin\.com|github\.com|@", url, re.I) or url.lower().split("/")[0].removeprefix("www.") in taken:
            continue
        if "." in url.split("/")[0] and not _EMAIL.search(text[max(0, m.start() - 40):m.end()]):
            out["portfolio_url"] = url
            break
    if m := _SCHOOL.search(text):
        school = re.split(r"\s{2,}|\s[|·•–—-]\s|,\s*(?=[A-Z][a-z]+,\s*[A-Z]{2})", m.group(0).strip())[0].strip(" ,")
        if 4 <= len(school) <= 80:
            out["school"] = school
    if m := _GRAD.search(text):
        out["grad_year"] = m.group(1)
    head = "\n".join(lines[:8])
    if m := _CITY_ST.search(head):
        if m.group(2) in US_STATES:
            out["city"], out["home_state"] = m.group(1), m.group(2)
    return out


# --- home area -----------------------------------------------------------------------------------------------------
def area_for(city: str, state: str) -> tuple[str, str]:
    """(home_state, home_cities) for a city: the ready-made metro list when the city is in one, else just the city."""
    city, state = (city or "").strip(), (state or "").strip().upper()
    key = re.sub(r"\s+", " ", city.lower().replace("saint ", "st ").replace("st. ", "st "))
    for _, (st, cities) in AREA_PRESETS.items():
        names = [c.strip() for c in cities.split(",")]
        norm = {re.sub(r"\s+", " ", c.replace("saint ", "st ").replace("st. ", "st ")) for c in names}
        if st == state and key in norm:
            return st, cities
    return state, city.lower()


# --- what you're looking for -----------------------------------------------------------------------------------------
@dataclass
class Field:
    key: str
    label: str
    blurb: str
    titles: list[str] = field(default_factory=list)


INTERN_WORDS = ["intern", "internship", "co-op", "apprentice", "apprenticeship", "fellow", "fellowship", "student",
                "summer", "trainee", "high school"]

FIELDS = [
    Field("cs", "Software & web", "Programming, web and app development, games, IT",
          ["software", "developer", "programmer", "web", "frontend", "front end", "backend", "back end", "full stack",
           "mobile", "app", "game", "computer science", "engineering", "IT", "technology"]),
    Field("data", "Data science", "Data analysis, statistics, dashboards, data engineering",
          ["data", "analytics", "analyst", "business intelligence", "statistics", "quantitative", "research"]),
    Field("ai", "AI & machine learning", "Machine learning, AI research, computer vision, language models",
          ["machine learning", "ml", "ai", "artificial intelligence", "deep learning", "computer vision", "nlp",
           "robotics", "research"]),
    Field("cyber", "Cybersecurity", "Security analysis, networks, ethical hacking, IT security",
          ["security", "cybersecurity", "cyber", "information security", "soc", "network", "penetration", "privacy"]),
    Field("chips", "Semiconductors & hardware", "Chips, electronics, embedded systems, electrical engineering",
          ["semiconductor", "hardware", "electrical", "electronics", "embedded", "firmware", "chip", "fpga", "asic",
           "vlsi", "process engineer", "manufacturing", "test engineer"]),
    Field("any", "Not sure yet", "Every internship and student program, any field",
          []),
]
FIELD_KEYS = [f.key for f in FIELDS]


def searches_for(keys: list[str], high_school: bool) -> list[tuple[str, SearchSpec]]:
    """One saved search per field picked (name, spec). Internship words are required in the title."""
    out = []
    for f in FIELDS:
        if f.key not in keys:
            continue
        spec = SearchSpec(include_keywords=list(f.titles), require_keywords=list(INTERN_WORDS),
                          sources=["watchlist", "discover", "local"], no_degree_only=high_school)
        out.append((f"{f.label} internships", spec))
    return out


# --- checks ----------------------------------------------------------------------------------------------------------
def check_step(step: str, values: dict) -> dict[str, str]:
    """Problems with a step's answers, by field name (empty = can continue)."""
    v = {k: str(values.get(k) or "").strip() for k in values}
    errors: dict[str, str] = {}
    if step == "you":
        if len(v.get("name", "")) < 2:
            errors["name"] = "Add your name."
        if not _EMAIL.fullmatch(v.get("email", "")):
            errors["email"] = "Add an email address you check."
        if not v.get("city"):
            errors["city"] = "Add your city, so local jobs show up first."
        if v.get("home_state", "").upper() not in US_STATES:
            errors["home_state"] = "Pick your state."
    elif step == "school":
        if v.get("student_level") not in LEVELS:
            errors["student_level"] = "Pick one."
        year = v.get("grad_year", "")
        if not re.fullmatch(r"(?:19|20)\d\d", year):
            errors["grad_year"] = "Add your graduation year, e.g. 2027."
    elif step == "links":
        for k, host in (("linkedin_url", "linkedin.com"), ("github_url", "github.com")):
            if v.get(k) and host not in v[k].lower():
                errors[k] = f"That doesn't look like a {host} link."
        if len(v.get("about", "")) > 1200:
            errors["about"] = "Keep it under about 200 words."
    elif step == "looking":
        if not [k for k in values.get("fields", []) if k in FIELD_KEYS]:
            errors["fields"] = "Pick at least one."
    return errors


def next_step(step: str) -> Optional[str]:
    keys = [k for k, _ in STEPS]
    i = keys.index(step)
    return keys[i + 1] if i + 1 < len(keys) else None
