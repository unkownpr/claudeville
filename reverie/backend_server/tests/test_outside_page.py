"""The owner's outside panel (templates/home/outside_*.html) and the replay /feed stub.

The page is plain JS, so these tests render the templates and pin the contract:
form parts, CSRF on the single POST site, Turkish feed labels, textContent only,
and the stats fields the page reads.
"""

import os
import re
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
FRONTEND = REPO / "environment" / "frontend_server"
sys.path.insert(0, str(FRONTEND))
sys.path.insert(0, str(REPO / "reverie"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "frontend_server.settings")

import django  # noqa: E402

django.setup()

from django.template.loader import render_to_string  # noqa: E402

import replay_backend  # noqa: E402

CTX = {"persona_names": [("Ayşe Demir", "Ayşe Demir")]}


def render(name):
    return render_to_string(f"home/{name}", CTX)


class PanelTest(unittest.TestCase):
    def test_panel_renders_form_parts(self):
        html = render("outside_panel.html")
        for ident in (
            "outside-form", "outside-action", "outside-name", "outside-text", "outside-amount",
            "outside-place", "outside-item", "outside-at", "outside-event", "outside-error",
            "outside-wallet", "outside-events", "outside-stats", "player-log",
        ):
            self.assertIn(f'id="{ident}"', html)
        self.assertIn("Ayşe Demir", html)
        for action, label in (
            ("say", "Konuş"), ("give", "Para ver"), ("order", "Sipariş"),
            ("event", "Olay duyur"), ("event_cancel", "Olay iptal"),
        ):
            self.assertRegex(html, rf'<option value="{action}"[^>]*>{label}</option>')
        for item, label in (
            ("meal", "Yemek"), ("snack", "Atıştırmalık"), ("drink", "İçecek"), ("purchase", "Alışveriş"),
        ):
            self.assertRegex(html, rf'<option value="{item}"[^>]*>{label}</option>')

    def test_script_renders_and_posts_once_with_csrf(self):
        js = render("outside_script.html")
        self.assertIn("/api/outside/", js)
        self.assertIn("/api/feed/", js)
        self.assertEqual(js.count('method: "POST"'), 1)
        self.assertEqual(js.count('"X-CSRFToken": CSRF_TOKEN'), 1)

    def test_feed_types_have_turkish_lines(self):
        js = render("outside_script.html")
        for kind in ("say", "reply", "give", "order", "event", "event_cancel"):
            self.assertRegex(js, rf"\b{kind}:\s*(\(|function|\w+\s*=>)", kind)
        for text in ("TL verdi", "sipariş verdi", "Olay duyuruldu", "Olay iptal edildi"):
            self.assertIn(text, js)

    def test_only_text_content_is_used(self):
        for name in ("outside_script.html", "outside_panel.html"):
            self.assertNotIn("innerHTML", render(name))
            self.assertNotIn("insertAdjacentHTML", render(name))
        self.assertIn("textContent", render("outside_script.html"))

    def test_model_status_lines(self):
        js = render("outside_script.html")
        self.assertIn("Yerel model: ", js)
        self.assertIn("bekleyen ", js)
        self.assertIn("Duraklatıldı: model sunucusu yanıt vermiyor", js)

    def test_openai_hides_budget_controls(self):
        js = render("outside_script.html")
        self.assertRegex(js, r"provider\s*===\s*[\"']openai[\"']")
        for ident in ("budget-panel", "start-budget"):
            self.assertIn(ident, js)

    def test_tl_wallet_uses_visitor_money(self):
        js = render("outside_script.html")
        self.assertIn("visitor.money", js)
        self.assertIn(" TL", js)


class DiaryPanelTest(unittest.TestCase):
    def test_panel_has_the_diary_section(self):
        html = render("outside_panel.html")
        self.assertIn("Günlük", html)
        for ident in ("diary-name", "diary-log", "diary-msg"):
            self.assertIn(f'id="{ident}"', html)
        self.assertRegex(html, r'<select id="diary-name"[^>]*>\s*<option value="Ayşe Demir">')

    def test_script_reads_the_diary_api_and_sets_text_only(self):
        js = render("outside_script.html")
        self.assertIn("/api/diary/", js)
        self.assertIn("?name=", js)
        self.assertIn("&limit=", js)
        self.assertIn("t.textContent = e.text", js)
        self.assertIn("Henüz günlük yazılmadı.", js)
        self.assertIn("Bu sakin için günlük bulunamadı.", js)
        self.assertEqual(js.count('method: "POST"'), 1)


class ReplayStubTest(unittest.TestCase):
    def test_feed_has_stats_and_places(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "movement").mkdir()
            (Path(tmp) / "movement" / "0.json").write_text(
                '{"persona": {"A": {"movement": [1, 2]}}, "meta": {"curr_time": "x"}}'
            )
            app = replay_backend.create_app(tmp, 0)
            data = app.test_client().get("/feed?after=0").get_json()
        self.assertEqual(data["items"], [])
        self.assertEqual(data["visitor"]["money"], 1000)
        self.assertEqual(data["places"], [])
        self.assertEqual(data["shops"], [])
        stats = data["stats"]
        for key in ("provider", "model", "calls", "failed", "waiting", "down", "last_error"):
            self.assertIn(key, stats)
        self.assertFalse(stats["down"])
        self.assertTrue(re.match(r"^\w+$", stats["provider"]))

    def test_diary_stub_has_the_real_body_with_no_entries(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "movement").mkdir()
            (Path(tmp) / "movement" / "0.json").write_text(
                '{"persona": {"A": {"movement": [1, 2]}}, "meta": {"curr_time": "x"}}'
            )
            response = replay_backend.create_app(tmp, 0).test_client().get("/diary?name=A&limit=5")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"name": "A", "entries": []})


if __name__ == "__main__":
    unittest.main()
