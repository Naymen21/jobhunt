"""Starter list of local programs that take high school students, by state, and job boards to check by hand.

Every page was opened and its robots.txt checked on 2026-12-04. Programs with residency or income rules say so in
`note`, which the Local tab shows next to the name, so nobody spends time on one they can't join."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class StarterOrg:
    name: str
    website: str  # the program page to read
    city: str
    kind: str
    note: str = ""


@dataclass(frozen=True)
class ManualBoard:
    name: str
    url: str
    why: str  # what it has, and why jobhunt can't read it for you


STARTER: dict[str, list[StarterOrg]] = {
    "MN": [
        StarterOrg("India Association of Minnesota", "https://iamn.org/join-us/", "Minneapolis", "Nonprofit",
                   "High school (14+), college and young professionals; unpaid leadership roles with mentoring."),
        StarterOrg("Genesys Works Twin Cities", "https://genesysworks.org/locations/twin-cities/", "Saint Paul", "Nonprofit",
                   "Paid year-long corporate internships (IT, business) for seniors; apply as a junior, usually from January."),
        StarterOrg("Step Up (City of Minneapolis)", "https://www.minneapolismn.gov/government/programs-initiatives/step-up/",
                   "Minneapolis", "City program",
                   "Minneapolis residents only, ages 14-21. Paid summer internships; applications usually open in January."),
        StarterOrg("Right Track (City of Saint Paul)", "https://www.stpaul.gov/departments/parks-and-recreation/right-track",
                   "Saint Paul", "City program",
                   "Saint Paul residents only, with income or barrier-to-employment rules. Paid summer jobs and internships."),
        StarterOrg("Science Museum of Minnesota: Kitty Andersen Youth Science Center", "https://smm.org/educators/kaysc/",
                   "Saint Paul", "Museum", "Paid teen crews (grades 9-12), including a technology crew."),
        StarterOrg("Minnesota Historical Society", "https://www.mnhs.org/internships", "Saint Paul", "Museum"),
    ],
}

MANUAL_BOARDS: dict[str, list[ManualBoard]] = {
    "MN": [
        ManualBoard("Minnesota Council of Nonprofits job board", "https://minnesotanonprofits.org/career-center",
                    "About 1,100 Minnesota nonprofit jobs, internships and volunteer roles a month (filter by Internship). "
                    "It blocks automated reading, so open it yourself."),
        ManualBoard("Idealist: Minnesota", "https://www.idealist.org/en/nonprofit-jobs-minnesota",
                    "Nonprofit jobs, internships and volunteering; filter by your city. Its terms forbid bots, so check it yourself."),
    ],
    "": [
        ManualBoard("Idealist", "https://www.idealist.org/",
                    "Nonprofit jobs, internships and volunteering; filter by your city. Its terms forbid bots, so check it yourself."),
        ManualBoard("Handshake", "https://joinhandshake.com/",
                    "Mostly college students, but some high schools have accounts. It needs a login, so check it yourself."),
    ],
}


def starter_for(state: str) -> list[StarterOrg]:
    return list(STARTER.get((state or "").upper(), []))


def manual_boards_for(state: str) -> list[ManualBoard]:
    mine = MANUAL_BOARDS.get((state or "").upper(), [])
    names = {b.name.split(":")[0] for b in mine}
    return mine + [b for b in MANUAL_BOARDS[""] if b.name not in names]
