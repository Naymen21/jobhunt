---
description: Read local organizations' pages that mention opportunities in no clear format, and save what's there
---

Some pages on the local organizations' sites in Jobs > Local talk about internships, volunteer roles or youth
programs, but not in a format jobhunt can read by itself. Read them and save the real opportunities.

## 1. Get the pages

```
.venv/bin/python -m applications pending pages
```

(On Windows: `.venv/Scripts/python`.) It prints `pending_total` and up to 5 `pages`, each with `page_id`,
`organization`, `kind`, `city`, `url`, `title` and the page `text`. If there are none, say so and stop.

## 2. Read each page

List only real opportunities a student could apply or sign up for: internships, fellowships, apprenticeships,
volunteer roles, youth or teen programs, part-time jobs. Not events, donation drives, past news, staff bios or
"contact us". Use only what the page says; never invent a deadline, pay or eligibility.

For each opportunity:
- `title` (required, up to 140 characters): the page's own name for it.
- `description`: 1-3 plain sentences of what you'd do.
- `who_can_apply`: ages, grades, school level, residency, exactly as stated. Empty if not stated.
- `status`: `open`, `closed`, or `unknown`.
- `deadline`: as written ("March 15, 2027"), or empty.
- `pay`: as written ("$15/hour", "stipend", "unpaid"), or empty.
- `url`: the link to apply or read more if the page gives one, else empty (the page's own url is used).

A page with nothing real still gets an entry with `"opportunities": []` so it isn't shown again.

## 3. Save

Write `data/handoff/pages.json`:

```json
[{"page_id": 4, "opportunities": [{"title": "Summer Youth Media Intern", "description": "Help film and edit short videos about community events.", "who_can_apply": "Ages 15-18, Hennepin County residents", "status": "open", "deadline": "April 1, 2027", "pay": "$15/hour", "url": ""}]},
 {"page_id": 5, "opportunities": []}]
```

Then run:

```
.venv/bin/python -m applications save pages data/handoff/pages.json
```

If it prints errors, fix those entries and save again. Nothing is saved until every entry passes.

## 4. Summary

A short table: organization, opportunity, who can apply, status. Then how many pages are left (`pending_total` minus
what you saved; run the command again if there are more), and remind them the opportunities appear in searches with
the Local websites source at their next run.
