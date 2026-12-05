"""Jobs > Local: local organizations whose own websites are read for opportunities, OpenStreetMap suggestions,
and job boards to check by hand. The scanning lives in jobsearch.local / jobsearch.osm; this only drives it."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from jobsearch.filters import SearchSpec
from jobsearch.local_starter import manual_boards_for
from jobsearch.student import current as student
from storage.jobs_repo import JobRepo
from storage.local_repo import LocalRepo

from ..jobs import local_scans
from ..templating import templates

router = APIRouter(prefix="/jobs/local")
repo = LocalRepo()
jobs_repo = JobRepo()
LOCAL_SEARCH_NAME = "Local opportunities"


def _recent(iso: Optional[str], days: int) -> bool:
    if not iso:
        return False
    try:
        when = datetime.fromisoformat(iso)
    except ValueError:
        return False
    when = when if when.tzinfo else when.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - when < timedelta(days=days)


def _local_search_id() -> Optional[int]:
    for row in jobs_repo.searches():
        if "local" in jobs_repo.spec_of(row).sources:
            return row.id
    return None


def ctx(**extra) -> dict:
    """Everything the Local panel shows. Seeds the starter list for your state the first time."""
    who = student()
    repo.seed_starter_once(who.home_state)
    import json
    watched = []
    for r in repo.orgs(watched=True):
        watched.append({"r": r, "jobs": json.loads(r.jobs_json or "[]"), "boards": json.loads(r.boards_json or "[]"),
                        "opened": _recent(r.opened_at, 14), "changed": _recent(r.changed_at, 7) and not _recent(r.opened_at, 14)})
    suggested = repo.orgs(watched=False)
    kinds = sorted({r.kind for r in suggested if r.kind})
    return {"active": "jobs", "tab": "local", "watched": watched, "suggested": suggested, "kinds": kinds,
            "counts": repo.counts(), "boards": manual_boards_for(who.home_state), "who": who,
            "osm_last": repo.osm_last(), "progress": local_scans.snapshot(), "local_search_id": _local_search_id(),
            **extra}


def _panel(request: Request, **extra):
    return templates.TemplateResponse(request, "partials/local.html", ctx(**extra))


@router.get("", response_class=HTMLResponse)
def panel(request: Request):
    return _panel(request)


@router.post("/add", response_class=HTMLResponse)
async def add(request: Request):
    form = await request.form()
    website = str(form.get("website") or "").strip()
    name = str(form.get("name") or "").strip()
    if not website:
        return _panel(request, error="Enter the organization's website or the page where it posts opportunities.")
    try:
        row, created = repo.add(name, website, city=str(form.get("city") or "").strip(), state=student().home_state,
                                kind="Added by you", source="you", watched=True)
    except ValueError as e:
        return _panel(request, error=str(e).capitalize() + ".")
    started = local_scans.start([row.id])
    notice = (f"Added {row.name}. " if created else f"{row.name} was already here; it's on your watched list. ") + \
             ("Reading its site now." if started else "It'll be read in the next scan (another scan is running).")
    return _panel(request, notice=notice, highlight=row.id)


@router.post("/scan", response_class=HTMLResponse)
async def scan(request: Request):
    form = await request.form()
    which = form.get("which") or "all"
    rows = repo.orgs(watched=True) if which == "all" else repo.due_for_scan()
    if not rows:
        return _panel(request, notice="Nothing to scan: watch some organizations first.")
    if not local_scans.start([r.id for r in rows]):
        return _panel(request, notice="A scan is already running.")
    return _panel(request)


@router.post("/{org_id}/scan", response_class=HTMLResponse)
def scan_one(request: Request, org_id: int):
    row = repo.get(org_id)
    if not row:
        raise HTTPException(404)
    if not row.watched:
        repo.update(org_id, watched=True, hidden=False)
    if not local_scans.start([org_id]):
        return _panel(request, notice="A scan is already running; try again when it finishes.")
    return _panel(request, highlight=org_id)


@router.post("/{org_id}/watch", response_class=HTMLResponse)
def watch(request: Request, org_id: int):
    if not repo.update(org_id, watched=True, hidden=False):
        raise HTTPException(404)
    return _panel(request, highlight=org_id)


@router.post("/watch-selected", response_class=HTMLResponse)
async def watch_selected(request: Request):
    form = await request.form()
    ids = [int(x) for x in form.getlist("org") if str(x).isdigit()]
    for i in ids:
        repo.update(i, watched=True, hidden=False)
    started = local_scans.start(ids) if ids and form.get("scan") == "1" else False
    n = len(ids)
    return _panel(request, notice=(f"Watching {n} more organization{'s' if n != 1 else ''}." +
                                   (" Reading their sites now." if started else " Press Scan to read them.")) if n else
                  "Tick the organizations to watch first.")


@router.post("/{org_id}/unwatch", response_class=HTMLResponse)
def unwatch(request: Request, org_id: int):
    row = repo.get(org_id)
    if not row:
        raise HTTPException(404)
    repo.update(org_id, watched=False)
    return _panel(request, notice=f"Stopped watching {row.name}. Its opportunities leave your searches at their next run.")


@router.post("/{org_id}/hide", response_class=HTMLResponse)
def hide(request: Request, org_id: int):
    if not repo.update(org_id, hidden=True, watched=False):
        raise HTTPException(404)
    return _panel(request)


@router.post("/{org_id}/delete", response_class=HTMLResponse)
def delete(request: Request, org_id: int):
    repo.delete(org_id)
    return _panel(request)


@router.post("/map", response_class=HTMLResponse)
def map_lookup(request: Request):
    who = student()
    if not who.home_state or not who.home_cities:
        return _panel(request, error="Set your home area first (Settings > Profile: your state and cities).")
    cities = [c.title() for c in who.home_cities if c != "twin cities"]
    if not local_scans.start_map_lookup(who.home_state, cities):
        return _panel(request, notice="Something is already running; try again when it finishes.")
    return _panel(request)


@router.post("/cancel", response_class=HTMLResponse)
def cancel(request: Request):
    local_scans.cancel()
    return _panel(request, notice="Stopping after the sites being read now.")


@router.get("/progress", response_class=HTMLResponse)
def progress(request: Request):
    snap = local_scans.snapshot()
    # When it has finished, the card carries a one-shot loader that reloads the whole panel with the results.
    return templates.TemplateResponse(request, "partials/local_progress.html",
                                      {"progress": snap, "reload": not snap.get("running")})


@router.post("/create-search")
def create_search():
    existing = _local_search_id()
    if existing:
        return Response(headers={"HX-Redirect": f"/jobs?search={existing}"})
    spec = SearchSpec(sources=["local"], local_any_title=True)
    row = jobs_repo.save_search(None, LOCAL_SEARCH_NAME, spec, True)
    return Response(headers={"HX-Redirect": f"/jobs?search={row.id}"})


@router.get("/page", include_in_schema=False)
def full_page():
    return RedirectResponse("/jobs?tab=local", status_code=303)
