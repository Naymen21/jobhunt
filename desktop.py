"""Open jobhunt in its own window instead of a browser tab (used by jobhunt.app on a Mac).

    <venv python> desktop.py

Starts the same local site as run.py (http://127.0.0.1:8000, localhost only) inside this process, shows it in a native
window, and stops the site when the window closes. If the site is already running (say from 'Start jobhunt.command'),
the window just uses it and leaves it running. Links that open in a new tab (job postings, company pages) open in your
normal browser. Build the Mac app with ./scripts/build_mac_app.sh (setup.command does it for you)."""
from __future__ import annotations

import sys
import threading
import time
import urllib.request
from pathlib import Path

import uvicorn
import webview

from run import HOST, PORT, URL

ROOT = Path(__file__).resolve().parent
ICON = ROOT / "app" / "static" / "app-icon.png"
TITLE = "jobhunt"

LOADING = """<!doctype html><html><body style="margin:0;height:100vh;display:flex;align-items:center;justify-content:center;
font:15px -apple-system,system-ui,sans-serif;color:#669bbc;background:#fdf0d5">Starting jobhunt&hellip;</body></html>"""

FAILED = """<!doctype html><html><body style="margin:0;padding:40px;font:15px/1.5 -apple-system,system-ui,sans-serif;
color:#003049;background:#fdf0d5"><h2>jobhunt couldn't start</h2><p>{reason}</p>
<p>Details are in <code>data/app.log</code> in the jobhunt folder. You can also try <b>Start jobhunt.command</b>,
which shows errors in a Terminal window.</p></body></html>"""


def site_is_up() -> bool:
    try:
        urllib.request.urlopen(URL + "/dashboard", timeout=1)
        return True
    except OSError:
        return False


def port_is_taken() -> bool:
    import socket
    with socket.socket() as s:
        return s.connect_ex((HOST, PORT)) == 0


def name_the_app() -> None:
    """Show 'jobhunt' and its icon in the Dock and menu bar instead of 'Python'."""
    if sys.platform != "darwin":
        return
    try:
        from AppKit import NSApplication, NSImage
        from Foundation import NSBundle
        info = NSBundle.mainBundle().localizedInfoDictionary() or NSBundle.mainBundle().infoDictionary()
        if info is not None:
            info["CFBundleName"] = TITLE
        if ICON.exists():
            NSApplication.sharedApplication().setApplicationIconImage_(NSImage.alloc().initWithContentsOfFile_(str(ICON)))
    except Exception:  # cosmetic only; never stop the app over it
        pass


class Site:
    """The local web server, run in a background thread of this process."""

    def __init__(self) -> None:
        self.server: uvicorn.Server | None = None
        self.thread: threading.Thread | None = None

    def start(self, timeout: float = 45) -> str | None:
        """Start the site (or reuse one that's already running). Returns None when it's up, else the reason."""
        if site_is_up():
            return None
        if port_is_taken():
            return (f"Another program is already using port {PORT}, so the site can't start there. Quit that "
                    f"program, then open jobhunt again.")
        self.server = uvicorn.Server(uvicorn.Config("app.main:app", host=HOST, port=PORT, log_level="warning"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if site_is_up():
                return None
            if not self.thread.is_alive():
                return "The site stopped while starting up."
            time.sleep(0.25)
        return "The site took too long to start."

    def stop(self) -> None:
        if self.server is not None:
            self.server.should_exit = True
            if self.thread is not None:
                self.thread.join(timeout=10)


def main() -> None:
    site = Site()
    webview.settings["ALLOW_DOWNLOADS"] = True  # cover letter PDF/DOCX, CSV exports, resumes
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    window = webview.create_window(TITLE, html=LOADING, width=1320, height=880, min_size=(900, 600),
                                   background_color="#fdf0d5", text_select=True)

    def boot() -> None:
        reason = site.start()
        if reason is None:
            window.load_url(URL)
        else:
            print(reason, file=sys.stderr)
            window.load_html(FAILED.format(reason=reason))
        bring_to_front()

    def bring_to_front() -> None:
        """Started in the background (the AppleScript version of jobhunt.app), macOS doesn't put the window on
        screen by itself. Ordering it front again once the app is running fixes that, and is harmless otherwise."""
        if sys.platform != "darwin":
            return
        try:
            from AppKit import NSApplication
            from PyObjCTools import AppHelper

            def front() -> None:
                app = NSApplication.sharedApplication()
                for w in app.windows():
                    if w.title() == TITLE:
                        w.makeKeyAndOrderFront_(None)
                        w.orderFrontRegardless()
                app.activateIgnoringOtherApps_(True)

            AppHelper.callAfter(front)
        except Exception:
            pass

    name_the_app()
    webview.start(boot, private_mode=False)  # private_mode=False keeps the site's theme choice between launches
    site.stop()


if __name__ == "__main__":
    main()
