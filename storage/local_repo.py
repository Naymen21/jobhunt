"""Local organizations (Jobs > Local): the starter list, OpenStreetMap suggestions, sites you add, and what each
weekly scan found. The scan itself is jobsearch.local; this only stores it."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlmodel import Session, select

from finder.models import now_iso
from jobsearch.local import LocalOrg, OrgScan, normalize_url, site_domain
from jobsearch.local_starter import starter_for
from jobsearch.models import Job
from jobsearch.osm import PITCHABLE, FoundOrg

from .db import engine
from .tables import LocalOrgRow, LocalPageRow, MetaRow

RESCAN_DAYS = 7
OSM_REFRESH_DAYS = 7


def _older_than(iso: Optional[str], days: int, now: Optional[datetime] = None) -> bool:
    if not iso:
        return True
    try:
        when = datetime.fromisoformat(iso)
    except ValueError:
        return True
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return (now or datetime.now(timezone.utc)) - when >= timedelta(days=days)


class LocalRepo:
    # -- reading ----------------------------------------------------------------------------------
    def orgs(self, *, watched: Optional[bool] = None, include_hidden: bool = False) -> list[LocalOrgRow]:
        with Session(engine) as s:
            q = select(LocalOrgRow)
            if watched is not None:
                q = q.where(LocalOrgRow.watched == watched)
            if not include_hidden:
                q = q.where(LocalOrgRow.hidden == False)  # noqa: E712
            rows = list(s.exec(q))
        return sorted(rows, key=lambda r: (r.source != "starter", r.name.lower()))

    def get(self, org_id: int) -> Optional[LocalOrgRow]:
        with Session(engine) as s:
            return s.get(LocalOrgRow, org_id)

    def by_domain(self, domain: str) -> Optional[LocalOrgRow]:
        with Session(engine) as s:
            return s.exec(select(LocalOrgRow).where(LocalOrgRow.domain == domain)).first()

    @staticmethod
    def as_org(row: LocalOrgRow) -> LocalOrg:
        return LocalOrg(row.name, row.website, row.city, row.state, row.kind, row.id)

    def jobs(self) -> list[Job]:
        """Every opportunity from the last scan of each watched organization: the "Local websites" search source."""
        out = []
        for row in self.orgs(watched=True):
            out += [Job.from_dict(d) for d in json.loads(row.jobs_json or "[]")]
        return out

    def due_for_scan(self, now: Optional[datetime] = None) -> list[LocalOrgRow]:
        return [r for r in self.orgs(watched=True) if _older_than(r.last_scanned, RESCAN_DAYS, now)]

    def counts(self) -> dict:
        rows = self.orgs(include_hidden=True)
        watched = [r for r in rows if r.watched and not r.hidden]
        return {"watched": len(watched), "suggested": sum(1 for r in rows if not r.watched and not r.hidden),
                "hidden": sum(1 for r in rows if r.hidden), "opportunities": sum(r.job_count for r in watched),
                "unchecked": sum(1 for r in watched if r.status == "unchecked"),
                "pending_pages": self.pending_page_count()}

    # -- adding -----------------------------------------------------------------------------------
    def seed_starter_once(self, state: str) -> int:
        """Add the starter programs for your state the first time it's known (Settings > Profile). Watched."""
        state = (state or "").upper()
        key = f"local_starter_seeded_{state}"
        if not state:
            return 0
        with Session(engine) as s:
            if s.get(MetaRow, key):
                return 0
            s.add(MetaRow(key=key, value=now_iso()))
            s.commit()
        n = 0
        for st in starter_for(state):
            if self.add(st.name, st.website, city=st.city, state=state, kind=st.kind, note=st.note, source="starter",
                        watched=True)[1]:
                n += 1
        return n

    def add(self, name: str, website: str, *, city: str = "", state: str = "", kind: str = "", note: str = "",
            source: str = "you", watched: bool = True) -> tuple[LocalOrgRow, bool]:
        """Add an organization by website (one per domain). An existing one gets watched/unhidden if you add it again."""
        website = normalize_url(website)
        domain = site_domain(website)
        if not domain or "." not in domain:
            raise ValueError("that doesn't look like a website address")
        with Session(engine) as s:
            row = s.exec(select(LocalOrgRow).where(LocalOrgRow.domain == domain)).first()
            if row:
                if source in ("you", "starter"):
                    row.watched, row.hidden = True, False
                    if source == "you" and website.rstrip("/").count("/") > 2:
                        row.website = website  # you pointed at a specific page: start there
                    s.add(row)
                    s.commit()
                    s.refresh(row)
                return row, False
            row = LocalOrgRow(domain=domain, name=(name or domain).strip()[:120], website=website, kind=kind, city=city,
                              state=state.upper(), note=note, source=source, watched=watched, created_at=now_iso())
            s.add(row)
            s.commit()
            s.refresh(row)
            return row, True

    def update(self, org_id: int, **fields) -> Optional[LocalOrgRow]:
        with Session(engine) as s:
            row = s.get(LocalOrgRow, org_id)
            if not row:
                return None
            for k, v in fields.items():
                setattr(row, k, v)
            s.add(row)
            s.commit()
            s.refresh(row)
            return row

    def delete(self, org_id: int) -> None:
        with Session(engine) as s:
            row = s.get(LocalOrgRow, org_id)
            if row:
                for p in s.exec(select(LocalPageRow).where(LocalPageRow.org_id == org_id)):
                    s.delete(p)
                s.delete(row)
                s.commit()

    # -- OpenStreetMap ----------------------------------------------------------------------------
    def osm_due(self, now: Optional[datetime] = None) -> bool:
        with Session(engine) as s:
            meta = s.get(MetaRow, "local_osm_refreshed")
        return _older_than(meta.value if meta else None, OSM_REFRESH_DAYS, now)

    def osm_last(self) -> Optional[str]:
        with Session(engine) as s:
            meta = s.get(MetaRow, "local_osm_refreshed")
            return meta.value if meta else None

    def save_osm(self, found: list[FoundOrg], state: str) -> tuple[int, int]:
        """Suggestions (not watched) from OpenStreetMap; companies and nonprofits also go to Outreach > Find companies.
        Returns (new suggestions, sent to Find companies)."""
        from jobsearch.discover import DiscoveredCompany
        from .companies_repo import CompanyRepo
        new = pitched = 0
        companies = CompanyRepo()
        for f in found:
            _, created = self.add(f.name, f.website, city=f.city, state=state, kind=f.kind, source="osm", watched=False)
            new += created
            if f.kind in PITCHABLE:
                companies.upsert(DiscoveredCompany(name=f.name, source="osm", source_url="https://www.openstreetmap.org/",
                                                   website=f.website, location=f"{f.city}, {state}" if f.city else state,
                                                   local=True, industry=f.kind))
                pitched += 1
        with Session(engine) as s:
            meta = s.get(MetaRow, "local_osm_refreshed") or MetaRow(key="local_osm_refreshed")
            meta.value = now_iso()
            s.add(meta)
            s.commit()
        return new, pitched

    # -- scan results -----------------------------------------------------------------------------
    def save_scan(self, org_id: int, scan: OrgScan, now: Optional[str] = None) -> Optional[LocalOrgRow]:
        now = now or now_iso()
        with Session(engine) as s:
            row = s.get(LocalOrgRow, org_id)
            if not row:
                return None
            if scan.status in ("ok", "nothing"):
                if row.last_scanned and row.fingerprint and scan.fingerprint != row.fingerprint:
                    row.changed_at = now
                if row.open_state == "closed" and scan.open_state == "open":
                    row.opened_at = now
                jobs = list(scan.jobs)
                titles = {j.title.lower() for j in jobs}
                for page in scan.unclear:  # one row per page; re-read only if its text changed
                    old = s.exec(select(LocalPageRow).where(LocalPageRow.org_id == org_id, LocalPageRow.url == page.url)).first()
                    if old and old.text == page.text:
                        for d in json.loads(old.jobs_json or "[]"):  # keep what /read-pages already found there
                            if d["title"].lower() not in titles:
                                titles.add(d["title"].lower())
                                jobs.append(Job.from_dict(d))
                        continue
                    if old:
                        old.text, old.title, old.status, old.jobs_json = page.text, page.title, "pending", "[]"
                        s.add(old)
                    else:
                        s.add(LocalPageRow(org_id=org_id, url=page.url, title=page.title, text=page.text, created_at=now))
                row.jobs_json = json.dumps([j.to_dict() for j in jobs])
                row.job_count = len(jobs)
                row.fingerprint = scan.fingerprint
                row.open_state = scan.open_state
                row.boards_json = json.dumps([list(b) for b in scan.boards])
            row.status, row.message, row.last_scanned = scan.status, scan.message, now
            s.add(row)
            s.commit()
            s.refresh(row)
            return row

    # -- /read-pages handoff --------------------------------------------------------------------
    def pending_page_count(self) -> int:
        with Session(engine) as s:
            return len(list(s.exec(select(LocalPageRow.id).where(LocalPageRow.status == "pending"))))

    def pending_pages(self, limit: int = 5) -> list[dict]:
        with Session(engine) as s:
            pages = list(s.exec(select(LocalPageRow).where(LocalPageRow.status == "pending").order_by(LocalPageRow.id).limit(limit)))
            out = []
            for p in pages:
                org = s.get(LocalOrgRow, p.org_id)
                if org and org.watched:
                    out.append({"page_id": p.id, "organization": org.name, "kind": org.kind, "city": org.city,
                                "url": p.url, "title": p.title, "text": p.text})
            return out

    def save_page_results(self, results: list[dict]) -> int:
        """results: [{"page_id", "opportunities": [...]}] already checked. Adds them to the org's opportunities."""
        from jobsearch.local import jobs_from_ai
        added = 0
        with Session(engine) as s:
            for r in results:
                page = s.get(LocalPageRow, r["page_id"])
                org = s.get(LocalOrgRow, page.org_id) if page else None
                if not page or not org:
                    continue
                new = jobs_from_ai(self.as_org(org), page.url, r["opportunities"])
                current = [Job.from_dict(d) for d in json.loads(org.jobs_json or "[]")]
                titles = {j.title.lower() for j in current}
                fresh = [j for j in new if j.title.lower() not in titles]
                org.jobs_json = json.dumps([j.to_dict() for j in current + fresh])
                org.job_count = len(current) + len(fresh)
                if fresh:
                    org.changed_at = now_iso()
                    org.status = "ok"
                page.status, page.found, page.read_at = "done", len(new), now_iso()
                page.jobs_json = json.dumps([j.to_dict() for j in new])
                s.add(org)
                s.add(page)
                added += len(fresh)
            s.commit()
        return added
