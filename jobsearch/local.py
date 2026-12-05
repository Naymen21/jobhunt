"""Local opportunities: read local organizations' own websites (a nonprofit's internship page, a small company's
careers page, a museum's teen program) and turn what they post into `Job`s.

This is how a student finds things like a community association's high school internship, which never reach the big
job boards. Rules (CLAUDE.md): only the organization's own site, robots.txt obeyed (including Crawl-delay), slow and
polite, identifying User-Agent, a handful of pages per site, no logins, nothing submitted.

How a scan works (`scan_org`):
1. robots.txt, then the start page (a program page you gave, or the home page).
2. Candidate pages: links on those pages and sitemap entries whose address or link text looks like careers, jobs,
   internships, volunteering, youth or student programs. At most MAX_PAGES per site, best first.
3. Each page: structured job data (schema.org JobPosting) if present; otherwise headings that read like a role
   ("Web Development Intern", "Teen Crew Member"), each with the text under it; otherwise, for a program page
   ("IAM Internship Program ... Students aged 14+ ... apply"), one opportunity for the whole page.
   Pages that clearly talk about opportunities but don't fit any of those are kept as "unclear" so the optional
   /read-pages Claude Code command can read them.
4. Greenhouse / Lever / Ashby boards linked from the site are reported, so they can join the watchlist.

Whether applications are open or closed, deadlines and unpaid roles come out as flags (jobsearch.flags), from the
same text, so they work for every source."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Callable, Optional
from urllib.parse import urldefrag, urljoin, urlsplit

from bs4 import BeautifulSoup, Tag

from .models import Job, Pay
from .normalize import detect_job_type, detect_work_mode, html_to_text, map_job_type, parse_pay, to_iso

MAX_PAGES = 7  # opportunity pages read per site, after the start page
MAX_SECTION_CHARS = 3000
MAX_PAGE_CHARS = 6000
UNCLEAR_CHARS = 8000  # text kept for /read-pages

# Where opportunities live: in a link's address or its text.
_OPP_URL = re.compile(r"intern|career|jobs?\b|job[-_]|employment|join[-_]?(?:us|our[-_]team)|work[-_]with[-_]us|hiring|"
                      r"volunteer|get[-_]involved|opportunit|fellow|apprentice|youth|teen|student|positions?|openings?", re.I)
_OPP_TEXT = re.compile(r"\b(?:intern(?:ship)?s?|careers?|jobs?|employment|join (?:us|our team)|work (?:with|for) us|we'?re hiring|"
                       r"volunteer(?:ing)?|get involved|opportunit(?:y|ies)|fellowships?|apprenticeships?|youth (?:programs?|jobs?|"
                       r"employment)|teen (?:programs?|jobs?|crew)|students?|open (?:positions|roles)|openings)\b", re.I)
_SKIP_URL = re.compile(r"login|log-in|signin|sign-in|account|cart|checkout|donat|shop|store|calendar|\.(?:jpe?g|png|gif|svg|"
                       r"zip|mp4|mp3|docx?|xlsx?|pptx?)$|mailto:|tel:|javascript:|/wp-json/|/feed/?$|\?share=|/tag/|/author/", re.I)
_RANK = [  # higher first
    (re.compile(r"intern", re.I), 6), (re.compile(r"career|jobs?\b|job[-_]|employment|hiring|positions?|openings?", re.I), 5),
    (re.compile(r"youth|teen|student|fellow|apprentice", re.I), 4), (re.compile(r"volunteer|get[-_]involved|join", re.I), 3),
    (re.compile(r"opportunit", re.I), 2), (re.compile(r"/(?:blog|news|press|stories|events?)/", re.I), -4),
]

# A heading that names one role. Strong words alone are enough; general job words need to stand as the main noun.
_ROLE_STRONG = re.compile(r"\b(?:intern(?:ship)?s?|fellow(?:ship)?s?|apprentice(?:ship)?s?|co-?op|volunteers?|"
                          r"crew(?: member)?|tutors?|aides?|ambassadors?|page|counselors?|camp staff|lifeguards?)\b", re.I)
_ROLE_JOB = re.compile(r"\b(?:assistant|associate|coordinator|specialist|technician|developer|engineer|analyst|designer|"
                       r"scientist|researcher|instructor|teacher|educator|writer|editor|manager|director|officer|"
                       r"representative|clerk|cashier|attendant|guide|host|operator|programmer|administrator)s?\b", re.I)
_SECTION_TITLE = re.compile(r"^(?:our |current |open |available |upcoming |featured |all |paid |unpaid |summer |student |"
                            r"youth |teen |volunteer |job |career )*(?:internships?|jobs|careers|positions|openings|roles|"
                            r"opportunities|volunteer(?:ing)?(?: opportunities)?|programs?|employment|how to apply|"
                            r"eligibility(?: criteria)?|faq|benefits|why .*|about .*|join (?:us|our team))\s*[:!?.]?$", re.I)
_PROGRAM_PAGE = re.compile(r"\b(?:internships?|intern program|youth (?:employment|internship|jobs?|career)|apprenticeships?|"
                           r"fellowships?|teen (?:programs?|crew|jobs?)|summer (?:jobs?|program)|work experience)\b", re.I)
_STRONG_OPP = re.compile(r"\b(?:intern(?:ship)?s?|careers?|jobs?|employment|hiring|volunteer(?:ing| opportunities)|"
                         r"fellowships?|apprenticeships?|open (?:positions|roles)|job openings)\b", re.I)
_APPLY = re.compile(r"\b(?:apply|application|applications|register|sign up|enroll|waitlist)\b", re.I)


@dataclass
class LocalOrg:
    name: str
    website: str  # home page or the program page to start from
    city: str = ""
    state: str = ""  # two letters
    kind: str = ""  # Nonprofit, Tech company, Museum...
    id: Optional[int] = None

    @property
    def domain(self) -> str:
        return site_domain(self.website)


@dataclass
class UnclearPage:
    url: str
    title: str
    text: str


@dataclass
class OrgScan:
    status: str  # ok | nothing | blocked | error
    message: str
    jobs: list[Job] = field(default_factory=list)
    boards: list[tuple[str, str]] = field(default_factory=list)  # (ats, board) found on the site
    unclear: list[UnclearPage] = field(default_factory=list)
    pages_read: int = 0
    open_state: str = ""  # open | closed | "" (unknown / mixed)

    @property
    def fingerprint(self) -> str:
        """Changes when an opportunity appears or goes, or opens or closes."""
        keys = sorted(f"{j.title.lower()}|{','.join(sorted(f.key for f in (j.flags or _flags(j))))}" for j in self.jobs)
        return hashlib.sha1("\n".join(keys).encode()).hexdigest()[:16]


def site_domain(url: str) -> str:
    host = (urlsplit(url if "://" in url else "https://" + url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def normalize_url(url: str) -> str:
    url = (url or "").strip()
    if url and "://" not in url:
        url = "https://" + url
    return urldefrag(url)[0]


# --- page reading ------------------------------------------------------------------------------------------------------

def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html or "", "lxml")


def page_title(soup: BeautifulSoup) -> str:
    t = soup.find("title")
    tab = _clean(t.get_text(" ")).split(" | ")[0].split(" – ")[0].split(" - ")[0][:120] if t else ""
    h1 = soup.find("h1")
    head = _clean(h1.get_text(" "))[:120] if h1 else ""
    if head and tab.lower().startswith(head.lower()) and len(tab) > len(head):
        return tab  # <h1>Kitty Andersen</h1> styled apart from "Youth Science Center": the tab title has it whole
    return head or tab


def main_text(soup: BeautifulSoup) -> str:
    """The page's readable text without menus, headers and footers (on a copy; the soup is left alone)."""
    body = _soup(str(soup.find("main") or soup.find(attrs={"role": "main"}) or soup.body or soup))
    for t in body(["script", "style", "noscript", "nav", "header", "footer", "form", "svg", "iframe"]):
        t.decompose()
    for t in body.select('[class*="menu"], [class*="navbar"], [id*="menu"], [class*="cookie"], [class*="breadcrumb"]'):
        t.decompose()
    return _clean(body.get_text(" "))


def opportunity_links(base_url: str, html: str) -> list[tuple[str, str]]:
    """(url, link text) on the same site that look like they lead to opportunities."""
    domain = site_domain(base_url)
    out, seen = [], set()
    for a in _soup(html).find_all("a", href=True):
        href = normalize_url(urljoin(base_url, a["href"]))
        text = _clean(a.get_text(" "))[:120]
        if not href.startswith("http") or site_domain(href) != domain or _SKIP_URL.search(href) or href in seen:
            continue
        if _OPP_URL.search(urlsplit(href).path) or _OPP_TEXT.search(text):
            seen.add(href)
            out.append((href, text))
    return out


def rank_url(url: str, text: str = "") -> int:
    target = urlsplit(url).path + " " + text
    return sum(points for rx, points in _RANK if rx.search(target))


def _json_ld_postings(soup: BeautifulSoup) -> list[dict]:
    import json
    found = []
    for s in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(s.string or s.get_text() or "")
        except (ValueError, TypeError):
            continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            item = stack.pop()
            if isinstance(item, dict):
                kind = item.get("@type")
                if kind == "JobPosting" or (isinstance(kind, list) and "JobPosting" in kind):
                    found.append(item)
                stack.extend(v for k, v in item.items() if k in ("@graph", "itemListElement", "item"))
            elif isinstance(item, list):
                stack.extend(item)
    return found


# A role title ENDS in the role ("Web Development Intern", "Teen Crew Member", "Youth Internship Program"); headings where
# the word is only a modifier ("Internship Tracks & Focus Areas", "Volunteer Certificates") are sections, not roles.
_ROLE_TAIL = re.compile(r"\b(?:intern|interns|internships?|fellows?|fellowships?|apprentices?|apprenticeships?|co-?ops?|"
                        r"volunteers?|members?|crew|tutors?|aides?|ambassadors?|pages?|counselors?|staff|lifeguards?|"
                        r"assistants?|associates?|coordinators?|specialists?|technicians?|developers?|engineers?|analysts?|"
                        r"designers?|scientists?|researchers?|instructors?|teachers?|educators?|writers?|editors?|managers?|"
                        r"directors?|officers?|representatives?|clerks?|cashiers?|attendants?|guides?|hosts?|operators?|"
                        r"programmers?|administrators?|positions?)$", re.I)
_PROGRAM_TAIL = re.compile(r"\b(?:intern(?:ship)?|youth|teen|fellowship|apprentice(?:ship)?|summer|student|career|"
                           r"leadership|work|employment)\b.*\bprogram$", re.I)
_TAIL_CUT = re.compile(r"\s*[(\[].*$|\s+[-–—|:·]\s+.*$|,\s+.*$")
_NOT_ROLE = re.compile(r"\b(?:certificates?|portal|wait\s?list|interest form|faqs?|testimonials?|stories|spotlight|alumni|"
                       r"meet (?:our|the)|thank you|resources|overview|requirements|how to|tracks?|focus areas?|apply now)\b", re.I)
# Headings that start like a sentence or a menu ("Apply for an internship", "Become a Step Up intern", "Types of
# internships") or are made only of generic words ("Jobs and Internships", "Undergraduate and Graduate Internships").
_LEADING_VERB = re.compile(r"^(?:apply|become|join|learn|meet|find|see|explore|discover|get|start|types? of|other|more|"
                           r"about|on this page|job feature|featured|why|what|who|when|where|how)\b", re.I)
_GENERIC = {"internship", "internships", "intern", "interns", "job", "jobs", "and", "&", "undergraduate", "graduate",
            "high", "school", "college", "summer", "student", "students", "youth", "teen", "teens", "volunteer",
            "volunteers", "opportunities", "opportunity", "current", "open", "our", "paid", "unpaid", "programs", "program",
            "positions", "position", "careers", "career", "the", "for", "all", "available", "upcoming", "employment", "/",
            "-", "seasonal", "part-time", "full-time", "fellowships", "apprenticeships"}
_WIDGET = re.compile(r"chat|widget|modal|popup|pop-up|cookie|toast|bot\b|assistant|newsletter|subscribe", re.I)


def _is_role_heading(text: str) -> bool:
    text = _clean(text)
    if not (3 <= len(text) <= 90) or _SECTION_TITLE.match(text) or text.endswith("?") or len(text.split()) > 12:
        return False
    if _NOT_ROLE.search(text) or _LEADING_VERB.match(text):
        return False
    words = [w for w in re.split(r"[\s,]+", text.lower()) if w and not re.fullmatch(r"(?:19|20)\d\d", w)]
    if len(words) < 2 or (all(w in _GENERIC for w in words) and not _PROGRAM_TAIL.search(text)):
        return False
    if not (_ROLE_STRONG.search(text) or _ROLE_JOB.search(text) or _PROGRAM_TAIL.search(text)):
        return False
    parts = [_TAIL_CUT.sub("", text)] + [p.strip() for p in re.split(r"\s+[-–—|:·/]\s+|:\s+", text)]
    return any(_ROLE_TAIL.search(p) or _PROGRAM_TAIL.search(p) for p in parts if p)


def _in_widget(tag: Tag) -> bool:
    for parent in tag.parents:
        attrs = " ".join([parent.get("id") or ""] + list(parent.get("class") or [])) if isinstance(parent, Tag) else ""
        if attrs and _WIDGET.search(attrs):
            return True
    return False


def _section_text(heading: Tag) -> str:
    """Text after a heading up to the next heading of the same or a higher level."""
    level = int(heading.name[1]) if heading.name and heading.name[1:].isdigit() else 6
    parts = []
    for el in heading.find_all_next():
        if el.name and re.fullmatch(r"h[1-6]", el.name) and int(el.name[1]) <= level:
            break
        if el.name in ("p", "li", "td", "dd", "span", "div") and not el.find(["p", "li", "div", "td"]):
            t = _clean(el.get_text(" "))
            if t and (not parts or parts[-1] != t):
                parts.append(t)
        if sum(len(p) for p in parts) > MAX_SECTION_CHARS:
            break
    return " ".join(parts)[:MAX_SECTION_CHARS]


def _location(org: LocalOrg) -> str:
    from .student import US_STATES
    state = org.state.upper()
    if org.city and state:
        return f"{org.city}, {state}"
    return org.city or (US_STATES.get(state, "").title() if state else "")


def _job(org: LocalOrg, title: str, url: str, description: str, *, pay: Optional[Pay] = None, posted: Optional[str] = None,
         location: str = "", explicit_type: Optional[str] = None) -> Job:
    title = _clean(title)[:140]
    key = hashlib.sha1(f"{org.domain}|{title.lower()}".encode()).hexdigest()[:16]
    location = location or _location(org)
    job_type = detect_job_type(title, explicit_type)
    if job_type is None and re.search(r"\bintern|\bfellow|\bapprentice|\bco-?op\b", title + " " + description[:400], re.I):
        job_type = "internship"
    return Job(source="local", source_id=key, company=org.name, title=title, url=url, apply_url=url, location=location,
               work_mode=detect_work_mode(location, title, description), job_type=job_type,
               pay=pay or parse_pay(description), posted_at=posted, description=description[:MAX_PAGE_CHARS],
               department=org.kind)


def extract(org: LocalOrg, url: str, html: str) -> tuple[list[Job], Optional[UnclearPage]]:
    """Opportunities on one page, or the page itself as "unclear" when it's clearly about opportunities but has no
    structure to read."""
    soup = _soup(html)
    jobs: list[Job] = []

    for p in _json_ld_postings(soup):  # structured data first: the most reliable
        loc = ""
        place = p.get("jobLocation")
        place = place[0] if isinstance(place, list) and place else place
        if isinstance(place, dict):
            addr = place.get("address") or {}
            if isinstance(addr, dict):
                loc = ", ".join(x for x in (addr.get("addressLocality"), addr.get("addressRegion")) if x)
        salary = p.get("baseSalary") or {}
        pay = None
        if isinstance(salary, dict) and isinstance(salary.get("value"), dict):
            v = salary["value"]
            unit = str(v.get("unitText") or "YEAR").lower()
            pay = Pay(v.get("minValue") or v.get("value"), v.get("maxValue"), salary.get("currency") or "USD",
                      {"hour": "hour", "month": "month", "week": "week"}.get(unit, "year"))
        etype = p.get("employmentType")
        etype = etype[0] if isinstance(etype, list) and etype else etype
        jobs.append(_job(org, str(p.get("title") or ""), normalize_url(urljoin(url, str(p.get("url") or url))),
                         html_to_text(str(p.get("description") or "")), pay=pay, posted=to_iso(p.get("datePosted")),
                         location=loc, explicit_type=map_job_type(str(etype)) if etype else None))
    if jobs:
        return [j for j in jobs if j.title], None

    text = main_text(soup)
    headings = [h for h in soup.find_all(re.compile(r"^h[1-5]$")) if not h.find_parent(["nav", "header", "footer"])]
    roles = [h for h in headings if _is_role_heading(h.get_text(" ")) and not _in_widget(h)]
    seen_titles = set()
    for h in roles:
        title = _clean(h.get_text(" "))
        if title.lower() in seen_titles:
            continue
        seen_titles.add(title.lower())
        body = _section_text(h)
        if len(roles) == 1 and (len(body) < 200 or _PROGRAM_TAIL.search(title)):
            body = text  # a page about one role or program: the whole page is its description (tracks, how to apply...)
        anchor = h.get("id") or ""
        jobs.append(_job(org, title, url + (f"#{anchor}" if anchor else ""), body))
    if jobs:
        return jobs, None

    title = page_title(soup)
    if _PROGRAM_PAGE.search(title + " " + text[:3000]) and _APPLY.search(text):
        name = re.split(r"\s+[|–—]\s+", title)[0].strip()  # "Youth Science Center | Science Museum" -> first part
        words = [w for w in re.split(r"[\s,]+", name.lower()) if w]
        story = re.search(r"/(?:blog|news|press|events?|stories|spotlights?)/", urlsplit(url).path, re.I)
        if 3 <= len(name) <= 90 and words and not story and not _NOT_ROLE.search(name) and not _LEADING_VERB.match(name):
            if all(w in _GENERIC for w in words):  # "Internships" -> "Internships at Minnesota Historical Society"
                name = f"{name} at {org.name}"
            return [_job(org, name, url, text)], None
        return [], UnclearPage(url, title, text[:UNCLEAR_CHARS])  # a program page without a usable name: Claude names it
    dated = re.search(r"/(?:19|20)\d\d/\d\d/|/(?:blog|news|press|events?|stories)/", urlsplit(url).path, re.I)
    if not dated and (_STRONG_OPP.search(title) or len(_STRONG_OPP.findall(text[:5000])) >= 3):
        return [], UnclearPage(url, title, text[:UNCLEAR_CHARS])
    return [], None


# --- scanning a site ---------------------------------------------------------------------------------------------------

def scan_org(org: LocalOrg, fetcher, *, robots_fn: Optional[Callable] = None, sitemap_fn: Optional[Callable] = None,
             cancel=None) -> OrgScan:
    """Read one organization's site politely. `fetcher` is a finder.http.PoliteFetcher (or a fake in tests)."""
    from finder.crawl.robots import load_robots
    from finder.crawl.sitemap import collect_sitemap_urls
    from .detect import boards_in
    robots_fn = robots_fn or load_robots
    sitemap_fn = sitemap_fn or collect_sitemap_urls

    start = normalize_url(org.website)
    parts = urlsplit(start)
    root = f"{parts.scheme}://{parts.netloc}"
    robots = robots_fn(root, fetcher)
    if robots.blocks_everything:
        return OrgScan("blocked", f"the site's robots.txt doesn't allow automated reading ({robots.detail})")
    if robots.crawl_delay and hasattr(fetcher, "delay"):
        fetcher.delay = max(fetcher.delay, min(robots.crawl_delay, 30.0))

    result = OrgScan("ok", "")
    queue: list[tuple[int, str, str]] = []  # (rank, url, link text)
    seen: set[str] = set()
    jobs_by_title: dict[str, Job] = {}
    boards: dict[tuple[str, str], None] = {}

    def read(url: str) -> Optional[str]:
        if url in seen or not robots.allowed(url):
            return None
        seen.add(url)
        res = fetcher.get(url)
        result.pages_read += 1
        if not res.ok or not res.is_html:
            return None
        return res.text

    def handle(url: str, html: str) -> None:
        for b in boards_in(html):
            boards[b] = None
        found, unclear = extract(org, url, html)
        for j in found:
            jobs_by_title.setdefault(j.title.lower(), j)
        if unclear and not found:
            result.unclear.append(unclear)
        for link, text in opportunity_links(url, html):
            if link not in seen:
                queue.append((rank_url(link, text), link, text))

    pages = [start] + ([root + "/"] if start.rstrip("/") != root else [])
    for url in pages:
        html = read(url)
        if html is None:
            continue
        # The start page itself is only read for links unless it's a program page you pointed at directly.
        if url == start and start.rstrip("/") != root:
            handle(url, html)
        else:
            for b in boards_in(html):
                boards[b] = None
            for link, text in opportunity_links(url, html):
                queue.append((rank_url(link, text), link, text))
    if not seen or result.pages_read == 0:
        return OrgScan("error", "couldn't read the site")
    if len(queue) < 3:  # few links on the page (menus built by JavaScript): try the sitemap
        try:
            urls = sitemap_fn(list(robots.sitemaps) or [root + "/sitemap.xml"], fetcher, robots.allowed)
        except Exception:
            urls = []
        for u in urls:
            u = normalize_url(u)
            if site_domain(u) == org.domain and _OPP_URL.search(urlsplit(u).path) and not _SKIP_URL.search(u):
                queue.append((rank_url(u), u, ""))

    budget = MAX_PAGES
    while queue and budget > 0:
        if cancel is not None and cancel.is_set():
            break
        queue.sort(key=lambda x: -x[0])
        _, url, _ = queue.pop(0)
        if url in seen:
            continue
        html = read(url)
        budget -= 1
        if html is not None:
            handle(url, html)

    result.jobs = list(jobs_by_title.values())
    result.boards = list(boards)
    keys = [{f.key for f in _flags(j)} for j in result.jobs]
    if keys and all("closed" in k for k in keys):
        result.open_state = "closed"
    elif keys and any("closed" not in k for k in keys):
        result.open_state = "open"
    n = len(result.jobs)
    if n:
        result.message = f"{n} opportunit{'y' if n == 1 else 'ies'} on {result.pages_read} page{'s' if result.pages_read != 1 else ''}"
    else:
        result.status = "nothing"
        result.message = (f"no opportunities posted ({result.pages_read} page{'s' if result.pages_read != 1 else ''} read"
                          + (f"; {len(result.unclear)} page{'s' if len(result.unclear) != 1 else ''} for /read-pages" if result.unclear else "")
                          + ")")
    if result.boards:
        result.message += "; job board found: " + ", ".join(f"{a} ({b})" for a, b in result.boards)
    return result


def _flags(job: Job):
    from .flags import find_flags
    return find_flags(job.description, title=job.title)


# --- /read-pages handoff ---------------------------------------------------------------------------------------------

def jobs_from_ai(org: LocalOrg, url: str, items: list[dict]) -> list[Job]:
    """Opportunities Claude read from an unclear page (validated by `check_page_items`)."""
    out = []
    for it in items:
        desc = _clean(it.get("description", ""))
        extra = []
        if it.get("who_can_apply"):
            extra.append(f"Who can apply: {_clean(it['who_can_apply'])}.")
        if it.get("status") == "closed":
            extra.append("Applications are currently closed.")
        elif it.get("status") == "open":
            extra.append("Applications are open.")
        if it.get("deadline"):
            extra.append(f"Application deadline: {_clean(it['deadline'])}.")
        if it.get("pay"):
            extra.append(f"Pay: {_clean(it['pay'])}.")
        out.append(_job(org, it["title"], normalize_url(urljoin(url, it.get("url") or url)), " ".join([desc] + extra)))
    return out


def check_page_items(items) -> list[str]:
    """Problems with what Claude wants to save for one page (empty list = fine)."""
    if not isinstance(items, list):
        return ["opportunities must be a list (use [] when the page has none)"]
    problems = []
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            problems.append(f"item {i}: not an object")
            continue
        if not str(it.get("title") or "").strip():
            problems.append(f"item {i}: title is required")
        if len(str(it.get("title") or "")) > 140:
            problems.append(f"item {i}: title is longer than 140 characters")
        if it.get("status") not in (None, "", "open", "closed", "unknown"):
            problems.append(f"item {i}: status must be open, closed or unknown")
        for k in ("description", "who_can_apply", "deadline", "pay", "url"):
            if k in it and not isinstance(it[k], str):
                problems.append(f"item {i}: {k} must be text")
    return problems
