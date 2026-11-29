"""Security review S-4: the Content-Security-Policy must not block any of our own scripts or styles."""
import pytest

pytestmark = pytest.mark.e2e

PAGES = ["/", "/chat/", "/notes/", "/tasks/", "/settings/", "/notes/tags/", "/notes/graph/", "/weekly/", "/claude-log/"]


def test_no_csp_violations_on_main_pages(logged_page, live_server):
    violations = []
    logged_page.on("console", lambda m: violations.append(f"{m.type}: {m.text}")
                   if "Content Security Policy" in m.text or "Content-Security-Policy" in m.text else None)
    for path in PAGES:
        logged_page.goto(f"{live_server.url}{path}")
        logged_page.wait_for_load_state("networkidle")
    assert violations == []


def test_no_csp_violations_on_login_page(page, live_server):
    violations = []
    page.on("console", lambda m: violations.append(m.text) if "Content Security Policy" in m.text else None)
    page.goto(f"{live_server.url}/login/")
    page.wait_for_load_state("networkidle")
    assert violations == []
