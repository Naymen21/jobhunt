/* Guided tour: dims the page, glides a highlight box from one part of the app to the next, and explains each one.
   Moves between pages on its own (progress is kept in localStorage). Starts after setup (/review?tour=1) or from the
   "?" button in the top bar. Esc or Skip ends it; arrow keys move. No libraries, nothing leaves this computer. */
(() => {
  const KEY = "jobhunt-tour";
  const first = (document.querySelector(".me-label")?.textContent || "").trim();
  const STEPS = [
    { page: "/review", title: first && first !== "Settings" ? `Welcome, ${first}!` : "Welcome to jobhunt!",
      body: "Here's a one-minute tour of where everything lives. You can replay it anytime with the ? button at the top." },
    { page: "/review", sel: '[data-tour="review-head"]', title: "Review is your home base",
      body: "Every morning, what jobhunt prepared for you lands here: good matches, draft cover letters and emails. Read, tweak, click Looks good. Nothing is ever sent without you." },
    { page: "/jobs", sel: '[data-tour="search-list"]', title: "Your saved searches",
      body: "The fields you picked became searches that run every day. Click one to see its matches, or make a new one with your own titles and filters." },
    { page: "/jobs", sel: '[data-tour="jobs-tabs"]', title: "Searches, Local and Watchlist",
      body: "Local reads the websites of nonprofits, museums and city programs near you. Watchlist is the companies whose job boards are checked." },
    { page: "/jobs?tab=local", sel: '[data-tour="local-intro"]', title: "Opportunities near you",
      body: "Many local internships are posted only on an organization's own site. Watch the ones you like and you'll see Now open! the day applications open." },
    { page: "/applications", sel: '[data-tour="app-board"]', title: "Track every application",
      body: "Saved jobs move left to right: saved, drafting, applied, interviewing. Your cover letter and answers live on each card." },
    { page: "/outreach", sel: '[data-tour="outreach-tabs"]', title: "Reach real people",
      body: "Email someone at a company you applied to, or pitch a small local company with no posting at all. Claude drafts; you approve every email." },
    { page: "/outreach", sel: '[data-tour="nav-finder"]', title: "Finder",
      body: "Finds the right person at a company and checks that an email address really works." },
    { page: "/settings", sel: '[data-tour="settings-tabs"]', title: "Your profile and resume",
      body: "Change anything you entered in setup, upload a newer resume, or connect Gmail when you're ready to send emails." },
    { page: "/settings", sel: '[data-tour="tour-button"]', title: "That's it!",
      body: "Replay this tour anytime from here. Good luck. Go find something great.", last: true },
  ];

  let shade, spot, card, idx = 0;
  const here = () => location.pathname + (new URLSearchParams(location.search).get("tab") ? "?tab=" + new URLSearchParams(location.search).get("tab") : "");
  const save = (i) => { try { i === null ? localStorage.removeItem(KEY) : localStorage.setItem(KEY, String(i)); } catch (e) {} };
  const saved = () => { try { const v = localStorage.getItem(KEY); return v === null ? null : +v; } catch (e) { return null; } };

  function build() {
    if (shade) return;
    shade = document.createElement("div"); shade.className = "tour-shade";
    spot = document.createElement("div"); spot.className = "tour-spot";
    card = document.createElement("div"); card.className = "tour-card"; card.setAttribute("role", "dialog");
    card.setAttribute("aria-modal", "true"); card.setAttribute("aria-labelledby", "tour-title");
    card.innerHTML = `<div class="tour-top"><span class="tour-count"></span><button type="button" class="tour-x" aria-label="End the tour">×</button></div>
      <h2 id="tour-title" class="tour-title"></h2><p class="tour-body"></p>
      <div class="tour-dots" aria-hidden="true"></div>
      <div class="tour-actions"><button type="button" class="btn btn-quiet tour-back">Back</button><span class="grow"></span>
      <button type="button" class="btn primary tour-next">Next</button></div>`;
    document.body.append(shade, spot, card);
    card.querySelector(".tour-dots").innerHTML = STEPS.map(() => "<i></i>").join("");
    card.querySelector(".tour-x").onclick = end;
    card.querySelector(".tour-back").onclick = () => go(idx - 1);
    card.querySelector(".tour-next").onclick = () => go(idx + 1);
    shade.onclick = () => card.querySelector(".tour-next").focus();
    document.addEventListener("keydown", keys);
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, { passive: true });
    requestAnimationFrame(() => document.documentElement.classList.add("touring"));
  }

  function keys(ev) {
    if (!shade) return;
    if (ev.key === "Escape") end();
    else if (ev.key === "ArrowRight") go(idx + 1);
    else if (ev.key === "ArrowLeft") go(idx - 1);
  }

  function target() {
    const s = STEPS[idx];
    return s.sel ? [...document.querySelectorAll(s.sel)].find(el => el.offsetParent !== null || el.getClientRects().length) : null;
  }

  function place() {
    if (!shade) return;
    const el = target(), pad = 8, vw = innerWidth, vh = innerHeight;
    let r;
    if (el) {
      const b = el.getBoundingClientRect();
      r = { top: b.top - pad, left: b.left - pad, width: b.width + pad * 2, height: Math.min(b.height + pad * 2, vh - 40) };
      spot.classList.remove("is-center");
    } else {  // nothing to point at: the highlight shrinks to the middle and the card sits there
      r = { top: vh / 2, left: vw / 2, width: 0, height: 0 };
      spot.classList.add("is-center");
    }
    Object.assign(spot.style, { top: r.top + "px", left: r.left + "px", width: r.width + "px", height: r.height + "px" });
    const cw = Math.min(380, vw - 32), ch = card.offsetHeight || 220;
    let top, left;
    if (!el) { top = (vh - ch) / 2; left = (vw - cw) / 2; }
    else if (r.top + r.height + 16 + ch < vh) { top = r.top + r.height + 16; left = r.left; }      // below
    else if (r.top - 16 - ch > 0) { top = r.top - 16 - ch; left = r.left; }                          // above
    else if (r.left + r.width + 16 + cw < vw) { top = Math.max(16, r.top); left = r.left + r.width + 16; } // right
    else { top = vh - ch - 16; left = (vw - cw) / 2; }
    left = Math.max(16, Math.min(left, vw - cw - 16));
    top = Math.max(16, Math.min(top, vh - ch - 16));
    Object.assign(card.style, { top: top + "px", left: left + "px", width: cw + "px" });
  }

  function show() {
    const s = STEPS[idx];
    card.classList.remove("swap"); void card.offsetWidth; card.classList.add("swap");
    card.querySelector(".tour-count").textContent = `${idx + 1} of ${STEPS.length}`;
    card.querySelector(".tour-title").textContent = s.title;
    card.querySelector(".tour-body").textContent = s.body;
    card.querySelectorAll(".tour-dots i").forEach((d, i) => d.classList.toggle("on", i <= idx));
    card.querySelector(".tour-back").style.visibility = idx ? "visible" : "hidden";
    const next = STEPS[idx + 1];
    card.querySelector(".tour-next").textContent = s.last ? "Finish" : (idx === 0 ? "Show me around" :
      next && next.page.split("?")[0] !== location.pathname ? `Next: ${next.title.split(" ").slice(0, 3).join(" ")} →` : "Next");
    const el = target();
    if (el) {
      const b = el.getBoundingClientRect();
      if (b.top < 70 || b.bottom > innerHeight - 40) el.scrollIntoView({ block: "center", behavior: "smooth" });
    }
    place();
    setTimeout(place, 350);  // after a smooth scroll settles
    card.querySelector(".tour-next").focus({ preventScroll: true });
  }

  function go(i) {
    if (i < 0) return;
    if (i >= STEPS.length) return end();
    idx = i;
    save(i);
    const want = STEPS[i].page;
    if (want !== here()) {
      card?.classList.add("leaving");
      setTimeout(() => { location.href = want; }, 180);
      return;
    }
    build();
    show();
  }

  function end() {
    save(null);
    document.documentElement.classList.remove("touring");
    [shade, spot, card].forEach(n => n && n.classList.add("closing"));
    setTimeout(() => { [shade, spot, card].forEach(n => n && n.remove()); shade = spot = card = null; }, 250);
    document.removeEventListener("keydown", keys);
    if (new URLSearchParams(location.search).get("tour")) history.replaceState(null, "", location.pathname);
  }

  document.getElementById("tour-start")?.addEventListener("click", () => { save(0); go(0); });
  const fromSetup = new URLSearchParams(location.search).get("tour") === "1";
  const resume = saved();
  if (fromSetup && resume === null) { save(0); go(0); }
  else if (resume !== null && STEPS[resume]) {
    idx = resume;
    if (STEPS[idx].page === here()) { build(); setTimeout(show, 60); }
    else save(null);  // you left the tour by browsing elsewhere
  }
})();
