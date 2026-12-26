"""The shell of the site is as tall as the VISIBLE window (feedback from a phone, 26.12.2026).

`100vh` in Chrome on Android is the height with the address bar hidden: while the bar is shown, the bottom of a
page that tall hangs below the screen (half of the sudoku digit pad did). The shell uses `100dvh`; `100vh` may
stay only as a fallback written BEFORE it. A browser test cannot see the difference (a desktop window has no
bars), so the order is checked in the built stylesheet itself.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CSS = (ROOT / "static" / "css" / "styles.css").read_text(encoding="utf-8")
TEMPLATES = sorted((ROOT / "templates").rglob("*.html"))
SCREEN = "-".join(("h", "screen"))            # Tailwind's 100vh class; spelled in parts so its scanner never meets it


def declarations(selector, prop):
    """Values of `prop` in the rule of `selector`, in the order the browser reads them."""
    rules = re.findall(r"(?:^|[{},])" + re.escape(selector) + r"\{([^}]*)\}", CSS)
    assert rules, f"{selector} is not in styles.css — rebuild it (npm run build)"
    return [value for rule in rules for name, value in (part.split(":", 1) for part in rule.split(";") if ":" in part)
            if name == prop]


def test_app_height_is_dvh_and_vh_is_only_a_fallback_before_it():
    for selector, prop in ((".h-app", "height"), (".min-h-app", "min-height")):
        values = declarations(selector, prop)
        assert values[-1] == "100dvh", f"{selector}: the last {prop} wins and it is {values[-1]}"
        assert set(values[:-1]) <= {"100vh"}, values           # the minifier drops the fallback: its browsers all know dvh
    source = (ROOT / "static" / "css" / "input.css").read_text(encoding="utf-8")
    assert ".h-app { height: 100vh; height: 100dvh; }" in source and ".min-h-app { min-height: 100vh; min-height: 100dvh; }" in source


def test_no_rule_of_the_built_css_ends_up_with_100vh():
    """Whatever class it is: where 100vh is written, the same selector gets 100dvh later in the file."""
    for selector, prop in re.findall(r"([^{}]+)\{[^{}]*?([a-z-]+):100vh\b[^{}]*\}", CSS):
        assert declarations(selector, prop)[-1] == "100dvh", f"{selector}: {prop} stays 100vh"
    assert f".{SCREEN}{{" not in CSS and f".min-{SCREEN}{{" not in CSS


def test_templates_use_the_app_height_classes():
    for path in TEMPLATES:
        text = path.read_text(encoding="utf-8")
        assert SCREEN not in text and "100vh" not in text, path.name
    body = lambda name: re.search(r"<body[^>]*>", (ROOT / "templates" / name).read_text(encoding="utf-8")).group(0)   # noqa: E731
    for name in ("base.html", "admin_dashboard.html"):
        assert re.search(r'class="[^"]*\bh-app\b', body(name)) and "h-dvh" not in body(name), name
    for name in ("registration/login.html", "registration/login_2fa.html", "registration/register.html"):
        assert re.search(r'class="[^"]*\bmin-h-app\b', body(name)) and "min-h-dvh" not in body(name), name


def test_overlays_are_sized_by_the_visible_height():
    """Dialogs and the quick switcher must fit what is left of the window above the on-screen keyboard."""
    for name in ("base.html", "notes.html", "vault/weekly.html"):
        text = (ROOT / "templates" / name).read_text(encoding="utf-8")
        for value in re.findall(r"(?:max-h|pt)-\[(\d+[a-z]+)\]", text):
            if name == "notes.html" and value in ("40vh",):          # the explorer panel: part of a scrolling page
                continue
            assert value.endswith("dvh"), f"{name}: {value}"


def test_bottom_pinned_content_keeps_clear_of_the_gesture_bar():
    """safe-area-inset-bottom: the sudoku page, the chat composer, dialogs, the offline banner."""
    source = (ROOT / "static" / "css" / "input.css").read_text(encoding="utf-8")
    page = source.split(".sdk-page {", 1)[1].split("}", 1)[0]
    assert re.search(r"padding:[^;]*max\(0\.5rem, var\(--safe-bottom\)\)", page)
    assert "max(1rem, var(--safe-bottom))" in source.split(".modal-overlay {", 1)[1].split("}", 1)[0]
    assert "bottom: max(0.75rem, var(--safe-bottom))" in source.split("#offline-banner {", 1)[1].split("}", 1)[0]
    chat = (ROOT / "templates" / "ai-chat.html").read_text(encoding="utf-8")
    assert "padding-bottom:max(0.75rem,var(--safe-bottom))" in chat
    admin = re.search(r"<body[^>]*>", (ROOT / "templates" / "admin_dashboard.html").read_text(encoding="utf-8")).group(0)
    assert "padding-bottom:var(--safe-bottom)" in admin
    assert "env(safe-area-inset-bottom" in CSS and "viewport-fit=cover" in (ROOT / "templates" / "base.html").read_text(encoding="utf-8")


def test_stylesheet_address_changes_with_the_file(auth_client):
    """The service worker answers /static/ from its cache first. New HTML with the old stylesheet has no `.h-app`
    yet — a body with `overflow: hidden` and no height does not scroll at all. The address carries the hash of
    the file, so a new stylesheet is a new address and comes from the network together with the new HTML."""
    import hashlib

    from django.test import Client
    version = hashlib.md5((ROOT / "static" / "css" / "styles.css").read_bytes()).hexdigest()[:10]
    for html in (auth_client.get("/").content.decode(), auth_client.get("/settings/").content.decode(),
                 Client().get("/login/").content.decode()):             # a fresh client: not logged in
        assert f'href="/static/css/styles.css?v={version}"' in html
        assert 'styles.css"' not in html                       # no second link without the version
    for path in TEMPLATES:                                     # every page with a shell class: none is left behind
        text = path.read_text(encoding="utf-8")
        if re.search(r"<body[^>]*\b(min-)?h-app\b", text):
            assert "sudoku_asset 'css/styles.css'" in text and "static 'css/styles.css'" not in text, path.name
