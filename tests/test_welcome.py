"""First-launch setup: autofill from resume text, required vs optional answers, the redirect, and starter searches."""
import os
import tempfile

os.environ.setdefault("JOBHUNT_DB", os.path.join(tempfile.mkdtemp(), "test.db"))

from jobsearch.onboarding import area_for, autofill, check_step, searches_for

RESUME = """Jordan Rivera
Corcoran, MN · (612) 555-0123 · jordan.rivera@example.com
linkedin.com/in/jordan-rivera · github.com/jrivera · jordanbuilds.dev

EDUCATION
Wayzata High School, Plymouth, MN
Class of 2027 · GPA 3.9

PROJECTS
Tutoring scheduler (Python, Flask)
"""


def test_autofill_reads_only_what_is_there():
    f = autofill(RESUME)
    assert f["name"] == "Jordan Rivera"
    assert f["email"] == "jordan.rivera@example.com"
    assert f["phone"] == "(612) 555-0123"
    assert f["linkedin_url"].endswith("linkedin.com/in/jordan-rivera")
    assert f["github_url"].endswith("github.com/jrivera")
    assert f["portfolio_url"] == "jordanbuilds.dev"
    assert f["school"] == "Wayzata High School"
    assert f["grad_year"] == "2027"
    assert (f["city"], f["home_state"]) == ("Corcoran", "MN")
    assert autofill("") == {}


def test_area_uses_metro_list_when_city_is_in_it():
    state, cities = area_for("Corcoran", "mn")
    assert state == "MN" and "minneapolis" in cities and "corcoran" in cities
    assert area_for("Fargo", "ND") == ("ND", "fargo")


def test_required_and_optional():
    assert set(check_step("you", {})) == {"name", "email", "city", "home_state"}
    assert check_step("you", {"name": "Jo Ri", "email": "jo@example.com", "city": "Corcoran", "home_state": "MN"}) == {}
    assert check_step("school", {"student_level": "high_school", "grad_year": "27"}) == {"grad_year": "Add your graduation year, e.g. 2027."}
    assert check_step("links", {}) == {}  # all optional
    assert "linkedin_url" in check_step("links", {"linkedin_url": "example.com/me"})
    assert check_step("looking", {"fields": []}) and not check_step("looking", {"fields": ["cs"]})


def test_starter_searches():
    made = searches_for(["cs", "chips"], high_school=True)
    assert [n for n, _ in made] == ["Software & web internships", "Semiconductors & hardware internships"]
    spec = made[0][1]
    assert "local" in spec.sources and spec.no_degree_only and "intern" in spec.require_keywords


def test_setup_flow_end_to_end():
    from fastapi.testclient import TestClient
    from app.main import app
    from app.routes import welcome
    from storage.jobs_repo import JobRepo
    repo = JobRepo()
    repo.set_meta("onboarding_done", None)
    welcome._done_cache["done"] = False
    try:
        with TestClient(app) as c:
            r = c.get("/jobs", follow_redirects=False)
            assert r.status_code == 303 and r.headers["location"] == "/welcome"
            assert c.get("/welcome/resume").status_code == 200
            assert c.get("/static/style.css").status_code == 200  # files aren't redirected
            r = c.post("/welcome/resume/skip", follow_redirects=False)
            assert r.headers["location"] == "/welcome/you"
            r = c.post("/welcome/you", data={"name": "", "email": "nope"})
            assert r.status_code == 422 and "Add your name" in r.text
            r = c.post("/welcome/you", data={"name": "Jordan Rivera", "email": "jo@example.com", "city": "Corcoran",
                                             "home_state": "MN"}, follow_redirects=False)
            assert r.headers["location"] == "/welcome/school"
            c.post("/welcome/school", data={"student_level": "high_school", "grad_year": "2027"})
            r = c.post("/welcome/links", data={"skip": "1"}, follow_redirects=False)
            assert r.headers["location"] == "/welcome/looking"
            r = c.post("/welcome/looking", data={"fields": ["data"]}, follow_redirects=False)
            assert r.headers["location"] == "/review?tour=1"
            assert c.get("/jobs", follow_redirects=False).status_code == 200
        p = repo.profile()
        assert (p.name, p.home_state, p.grad_year) == ("Jordan Rivera", "MN", "2027") and "corcoran" in p.home_cities
        assert any(s.name == "Data science internships" for s in repo.searches())
    finally:
        repo.set_meta("onboarding_done", "test")
