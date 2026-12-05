"""The Mac app window (desktop.py): when to reuse a running site, when to refuse to start. No real server or window."""
import pytest

pytest.importorskip("webview")  # Mac-only dependency
import desktop  # noqa: E402


def test_reuses_a_site_that_is_already_running(monkeypatch):
    monkeypatch.setattr(desktop, "site_is_up", lambda: True)
    site = desktop.Site()
    assert site.start() is None
    assert site.server is None  # didn't start a second server
    site.stop()  # and closing the window leaves the other one alone


def test_explains_when_another_program_has_the_port(monkeypatch):
    monkeypatch.setattr(desktop, "site_is_up", lambda: False)
    monkeypatch.setattr(desktop, "port_is_taken", lambda: True)
    reason = desktop.Site().start()
    assert reason and str(desktop.PORT) in reason


def test_reports_a_server_that_dies_while_starting(monkeypatch):
    monkeypatch.setattr(desktop, "site_is_up", lambda: False)
    monkeypatch.setattr(desktop, "port_is_taken", lambda: False)

    class DeadServer:
        should_exit = False

        def __init__(self, config):
            pass

        def run(self):
            return  # exits at once, like a crash on import

    monkeypatch.setattr(desktop.uvicorn, "Server", DeadServer)
    assert desktop.Site().start(timeout=5) == "The site stopped while starting up."
