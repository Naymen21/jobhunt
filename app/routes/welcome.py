"""First-launch setup (/welcome): five short steps, then the guided tour. The rules live in jobsearch.onboarding."""
from __future__ import annotations

import json

from fastapi import APIRouter, File, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse

from finder.models import now_iso
from jobsearch.onboarding import FIELDS, STEPS, area_for, autofill, check_step, next_step, searches_for
from jobsearch.resume import ResumeError, extract_text
from jobsearch.student import LEVELS, US_STATES
from storage.jobs_repo import JobRepo

from ..templating import templates

router = APIRouter(prefix="/welcome")
repo = JobRepo()
STEP_KEYS = [k for k, _ in STEPS]
DONE_KEY = "onboarding_done"


_done_cache = {"done": False}


def done() -> bool:
    """Setup finished? Checked on every page load until it is, then remembered."""
    if not _done_cache["done"]:
        _done_cache["done"] = bool(repo.meta(DONE_KEY))
    return _done_cache["done"]


def _city_of(location: str) -> str:
    return (location or "").split(",")[0].strip()


def _page(request: Request, step: str, errors=None, values=None, notice: str = "", status: int = 200):
    p = repo.profile()
    resume = repo.default_resume()
    v = {**p.model_dump(), "city": _city_of(p.location), **(values or {})}
    picked = json.loads(repo.meta("onboarding_fields") or "[]")
    return templates.TemplateResponse(request, "welcome.html", {
        "step": step, "steps": STEPS, "index": STEP_KEYS.index(step), "v": v, "errors": errors or {}, "notice": notice,
        "resume": resume, "no_resume": repo.meta("onboarding_no_resume") == "1", "LEVELS": LEVELS,
        "STATES": sorted(US_STATES), "FIELDS": FIELDS, "picked": values.get("fields", picked) if values else picked,
        "autofilled": json.loads(repo.meta("onboarding_autofilled") or "[]"),
    }, status_code=status)


@router.get("", response_class=HTMLResponse)
def start():
    step = repo.meta("onboarding_step") or STEP_KEYS[0]
    return RedirectResponse(f"/welcome/{step if step in STEP_KEYS else STEP_KEYS[0]}", status_code=303)


@router.get("/{step}", response_class=HTMLResponse)
def show(request: Request, step: str):
    if step not in STEP_KEYS:
        return RedirectResponse("/welcome", status_code=303)
    return _page(request, step)


def _go(step: str):
    nxt = next_step(step)
    if nxt:
        repo.set_meta("onboarding_step", nxt)
        return RedirectResponse(f"/welcome/{nxt}", status_code=303)
    repo.set_meta(DONE_KEY, now_iso())
    repo.set_meta("onboarding_step", None)
    return RedirectResponse("/review?tour=1", status_code=303)


@router.post("/resume", response_class=HTMLResponse)
async def save_resume(request: Request, file: UploadFile = File(None)):
    if file is None or not file.filename:
        return _page(request, "resume", errors={"file": "Choose your resume (PDF or Word), or use \"I don't have one yet\"."})
    data = await file.read()
    try:
        kind, text = extract_text(file.filename, data)
    except ResumeError as e:
        return _page(request, "resume", errors={"file": str(e)})
    row = repo.add_resume("Main resume", file.filename, kind, data, text)
    if not row.is_default:
        repo.set_default_resume(row.id)
    repo.rescore(text)
    found = autofill(text)
    p = repo.profile()
    fill = {}
    for k in ("name", "email", "phone", "school", "grad_year", "linkedin_url", "github_url", "portfolio_url"):
        if found.get(k) and not getattr(p, k):
            fill[k] = found[k]
    if found.get("city") and not p.location:
        fill["location"] = f"{found['city']}, {found['home_state']}"
        if not p.home_state:
            fill["home_state"], fill["home_cities"] = area_for(found["city"], found["home_state"])
    if fill:
        repo.save_profile(fill)
        repo.apply_student()
    repo.set_meta("onboarding_autofilled", json.dumps(sorted(fill)))
    repo.set_meta("onboarding_no_resume", None)
    return _go("resume")


@router.post("/resume/skip", response_class=HTMLResponse)
def skip_resume():
    repo.set_meta("onboarding_no_resume", "1")
    return _go("resume")


@router.post("/{step}", response_class=HTMLResponse)
async def save(request: Request, step: str):
    if step not in STEP_KEYS or step == "resume":
        return RedirectResponse("/welcome", status_code=303)
    form = await request.form()
    if form.get("skip") and step == "links":  # everything on this step is optional
        return _go(step)
    values = {k: str(form.get(k) or "").strip() for k in form.keys() if k != "fields"}
    values["fields"] = form.getlist("fields")
    errors = check_step(step, values)
    if errors:
        return _page(request, step, errors=errors, values=values, status=422)
    if step == "you":
        state, cities = area_for(values["city"], values["home_state"])
        repo.save_profile({"name": values["name"], "email": values["email"], "phone": values.get("phone", ""),
                           "location": f"{values['city'].title() if values['city'].islower() else values['city']}, {state}",
                           "home_state": state, "home_cities": cities})
    elif step == "school":
        repo.save_profile({k: values.get(k, "") for k in ("student_level", "grad_year", "school", "degree_program")})
    elif step == "links":
        repo.save_profile({k: values.get(k, "") for k in ("linkedin_url", "github_url", "portfolio_url", "about")})
    elif step == "looking":
        keys = [k for k in values["fields"] if k in {f.key for f in FIELDS}]
        repo.set_meta("onboarding_fields", json.dumps(keys))
        who = repo.apply_student()
        existing = {r.name for r in repo.searches()}
        for name, spec in searches_for(keys, high_school=who.high_school if who else True):
            if name not in existing:
                repo.save_search(None, name, spec, True)
    repo.apply_student()
    return _go(step)


@router.post("/{step}/back", include_in_schema=False)
def back(step: str):
    i = STEP_KEYS.index(step) if step in STEP_KEYS else 0
    prev = STEP_KEYS[max(0, i - 1)]
    repo.set_meta("onboarding_step", prev)
    return RedirectResponse(f"/welcome/{prev}", status_code=303)
