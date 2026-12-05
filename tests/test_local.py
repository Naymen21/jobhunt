"""Jobs > Local: reading local organizations' own sites, OpenStreetMap suggestions, storage, the search source and
the /read-pages handoff. Saved sample pages and fakes only, never live sites."""
import json
import os
import tempfile

os.environ.setdefault("JOBHUNT_DB", os.path.join(tempfile.mkdtemp(), "test.db"))

from finder.crawl.robots import Robots, parse_robots
from finder.http import FetchResult
from jobsearch.filters import SearchSpec, evaluate
from jobsearch.local import LocalOrg, OrgScan, check_page_items, extract, jobs_from_ai, scan_org
from jobsearch.osm import build_query, parse
from jobsearch.runner import run_search

ORG = LocalOrg("Example Youth Center", "https://example.org/join-us", "Minneapolis", "MN", "Nonprofit", 1)

PROGRAM_PAGE = """<html><head><title>Join us | Example Youth Center</title></head><body>
<nav><a href="/">Home</a><a href="/careers">Careers</a><a href="/volunteer">Volunteer</a><a href="/blog">Blog</a></nav>
<main>
<h1>Join Us</h1>
<h2>Youth Internship Program</h2>
<p>Our summer internship is open to high school students ages 14 and up. Interns work on web development,
communications and event planning. This is an unpaid, volunteer position.</p>
<p>Applications for 2027 are closed. Join the waitlist for 2028.</p>
<a href="/apply">Apply</a>
</main>
<div class="chat-widget"><h3>Example Assistant</h3></div>
</body></html>"""

CAREERS_PAGE = """<html><head><title>Careers</title></head><body><main>
<h1>Careers</h1>
<h2>Communications Intern</h2>
<p>Paid internship, $16/hour, 10 hours a week. Open to high school juniors and seniors. Apply by April 1, 2027.</p>
<h2>Program Coordinator</h2>
<p>Full-time role coordinating our youth programs. Bachelor's degree required.</p>
<h2>Our Values</h2><p>We believe in community.</p>
<a href="https://job-boards.greenhouse.io/exampleyouth">See all openings</a>
</main></body></html>"""

BLOG_PAGE = "<html><body><h1>Our tool swap was a hit</h1><p>Thanks to all volunteers who came.</p></body></html>"


class FakeFetcher:
    def __init__(self, pages):
        self.pages, self.asked, self.delay = pages, [], 1.0

    def get(self, url, max_bytes=None, polite=True):
        self.asked.append(url)
        body = self.pages.get(url.rstrip("/")) or self.pages.get(url)
        if body is None:
            return FetchResult(url, 404, "text/html", b"")
        return FetchResult(url, 200, "text/html; charset=utf-8", body.encode())


def _robots(text=""):
    return lambda root, fetcher: parse_robots(root + "/robots.txt", text) if text else Robots(root + "/robots.txt", "missing")


def _no_sitemap(*a, **k):
    return []


def test_extract_program_page_flags_and_skips_widgets():
    jobs, unclear = extract(ORG, ORG.website, PROGRAM_PAGE)
    assert [j.title for j in jobs] == ["Youth Internship Program"]
    job = jobs[0]
    assert job.source == "local" and job.location == "Minneapolis, MN"
    keys = {f.key for f in job.flags} if job.flags else set()
    from jobsearch.flags import find_flags
    keys = keys or {f.key for f in find_flags(job.description, title=job.title)}
    assert {"hs_ok", "closed", "unpaid"} <= keys
    assert unclear is None


def test_extract_role_headings_ignores_section_titles():
    jobs, _ = extract(ORG, "https://example.org/careers", CAREERS_PAGE)
    titles = [j.title for j in jobs]
    assert "Communications Intern" in titles and "Program Coordinator" in titles
    assert "Our Values" not in titles and "Careers" not in titles
    intern = next(j for j in jobs if j.title == "Communications Intern")
    assert intern.job_type == "internship"
    assert "16" in intern.description


def test_scan_org_reads_politely_and_finds_boards():
    pages = {"https://example.org/join-us": PROGRAM_PAGE, "https://example.org": PROGRAM_PAGE,
             "https://example.org/careers": CAREERS_PAGE, "https://example.org/blog": BLOG_PAGE}
    fetcher = FakeFetcher(pages)
    scan = scan_org(ORG, fetcher, robots_fn=_robots("User-agent: *\nDisallow: /volunteer\nCrawl-delay: 5\n"),
                    sitemap_fn=_no_sitemap)
    assert scan.status == "ok"
    titles = {j.title for j in scan.jobs}
    assert {"Youth Internship Program", "Communications Intern"} <= titles
    assert not any("volunteer" in u for u in fetcher.asked)  # robots.txt respected
    assert fetcher.delay == 5  # Crawl-delay honored
    assert ("greenhouse", "exampleyouth") in scan.boards
    assert scan.open_state == "open"  # at least one opportunity isn't closed


def test_scan_org_blocked_by_robots():
    scan = scan_org(ORG, FakeFetcher({}), robots_fn=_robots("User-agent: *\nDisallow: /\n"), sitemap_fn=_no_sitemap)
    assert scan.status == "blocked"


def test_read_pages_items_checked_and_converted():
    assert check_page_items("nope")
    assert check_page_items([{"title": ""}])
    assert check_page_items([{"title": "X", "status": "maybe"}])
    assert check_page_items([{"title": "Teen Media Intern", "status": "open"}]) == []
    jobs = jobs_from_ai(ORG, "https://example.org/teens", [{"title": "Teen Media Intern", "description": "Film events.",
                                                             "who_can_apply": "Ages 15-18", "status": "open", "pay": "$15/hour"}])
    assert jobs[0].url == "https://example.org/teens" and "Ages 15-18" in jobs[0].description


OVERPASS = {"elements": [
    {"type": "node", "id": 1, "lat": 45.1, "lon": -93.5,
     "tags": {"name": "Corcoran Robotics", "office": "company", "website": "https://corcoranrobotics.example/",
              "addr:city": "Corcoran"}},
    {"type": "node", "id": 2, "lat": 45.1, "lon": -93.5,
     "tags": {"name": "Corcoran Robotics Shop", "shop": "electronics", "website": "https://corcoranrobotics.example/shop"}},
    {"type": "node", "id": 3, "lat": 45.0, "lon": -93.4,
     "tags": {"name": "Hennepin Library", "amenity": "library", "website": "https://www.facebook.com/lib"}},
    {"type": "node", "id": 4, "lat": 45.0, "lon": -93.4, "tags": {"name": "No Website Co", "office": "company"}},
]}


def test_osm_query_and_parse():
    q = build_query("MN", ["Corcoran", "St. Paul"])
    assert "Corcoran" in q and "around" in q and "Saint" in q
    found = parse(OVERPASS)
    sites = [f.website for f in found]
    assert len([s for s in sites if "corcoranrobotics" in s]) == 1  # one org per domain
    assert not any("facebook" in s for s in sites)  # social pages aren't websites
    assert all(f.name != "No Website Co" for f in found)


def test_repo_scan_changes_and_search_source():
    from storage.local_repo import LocalRepo
    repo = LocalRepo()
    repo.seed_starter_once("MN")
    assert repo.seed_starter_once("MN") == 0  # once only
    assert any(r.source == "starter" for r in repo.orgs(watched=True))
    row, created = repo.add("Example Youth Center", "https://example.org/join-us", city="Minneapolis", state="MN")
    assert created and row.watched

    closed_jobs, _ = extract(ORG, ORG.website, PROGRAM_PAGE)
    repo.save_scan(row.id, OrgScan("ok", "1 opportunity", jobs=closed_jobs, open_state="closed"), now="2026-11-01T00:00:00+00:00")
    reopened = PROGRAM_PAGE.replace("Applications for 2027 are closed. Join the waitlist for 2028.", "Applications are open now!")
    open_jobs, _ = extract(ORG, ORG.website, reopened)
    after = repo.save_scan(row.id, OrgScan("ok", "1 opportunity", jobs=open_jobs, open_state="open"), now="2026-11-08T00:00:00+00:00")
    assert after.opened_at and after.changed_at and after.job_count == 1

    # Local postings skip the title keywords, but excluded words still apply.
    spec = SearchSpec(include_keywords=["software"], sources=["local"], local_any_title=True, exclude_keywords=["coordinator"])
    local_jobs = repo.jobs()
    report = run_search(spec, [], client=None, local_jobs=local_jobs)
    assert any(r.job.title == "Youth Internship Program" for r in report.kept)
    strict = SearchSpec(include_keywords=["software"], sources=["local"], local_any_title=False)
    assert not evaluate(local_jobs[0], strict).passes


def test_unclear_pages_handoff():
    from storage.local_repo import LocalRepo
    from jobsearch.local import UnclearPage
    from applications.cli import main
    repo = LocalRepo()
    row, _ = repo.add("Teen Arts", "https://teenarts.example/")
    page = UnclearPage("https://teenarts.example/teens", "Teens", "Teens can join our summer media crew. Ask us how!")
    repo.save_scan(row.id, OrgScan("nothing", "no opportunities posted", unclear=[page]))
    pending = [p for p in repo.pending_pages(20) if p["organization"] == "Teen Arts"]
    assert len(pending) == 1
    path = os.path.join(tempfile.mkdtemp(), "pages.json")
    with open(path, "w") as f:
        json.dump([{"page_id": pending[0]["page_id"], "opportunities": [{"title": "Summer Media Crew", "status": "open"}]}], f)
    assert main(["save", "pages", path]) == 0
    assert repo.get(row.id).job_count == 1
    # A rescan with the same page text keeps what /read-pages found and doesn't ask again.
    repo.save_scan(row.id, OrgScan("nothing", "no opportunities posted", unclear=[page]))
    assert repo.get(row.id).job_count == 1
    assert not [p for p in repo.pending_pages(20) if p["organization"] == "Teen Arts"]


def test_cold_osm_source_includes_unsized():
    from outreach.cold import ColdFilters, matches
    company = {"source": "osm", "employees": None, "name": "Corcoran Robotics"}
    assert matches(company, ColdFilters(source="osm"))
