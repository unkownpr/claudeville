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
            "outside-events", "player-log", "talk-log", "card-tabs", "card-close",
            "outside-send", "outside-hint", "pane-diary", "pane-feed",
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
        self.assertNotIn("innerHTML", (FRONTEND / "templates" / "home" / "home.html").read_text())

    def test_model_status_lines(self):
        js = render("outside_script.html")
        self.assertIn("Yerel model: ", js)
        self.assertIn("bekleyen ", js)
        self.assertIn("Duraklatıldı: model sunucusu yanıt vermiyor", js)

    def test_budget_controls_only_for_the_claude_provider(self):
        # UI2: dollar fields show only when the feed says provider === "claude";
        # before that (and for any other provider) #settings-pop keeps `no-budget` (UI4: the popover).
        js = render("outside_script.html")
        self.assertRegex(js, r"provider\s*===\s*[\"']claude[\"']")
        self.assertIn('$("settings-pop").classList.toggle("no-budget", !claude)', js)
        home = (FRONTEND / "templates" / "home" / "home.html").read_text()
        self.assertIn('class="ui-overlay settings-pop no-budget"', home)  # hidden until the feed names claude
        css = (FRONTEND / "static_dirs" / "css" / "style.css").read_text()
        self.assertIn("#settings-pop.no-budget #start-budget-field,#settings-pop.no-budget #budget-panel", css.replace(",\n", ","))
        for ident in ('id="budget-panel"', 'id="start-budget-field"'):
            self.assertIn(ident, home)

    def test_tabs_drive_the_hidden_action_select(self):
        html = render("outside_panel.html")
        # the select stays (hidden) with every value the page posts, incl. event_cancel
        self.assertRegex(html, r'<select id="outside-action" hidden')
        tabs = re.findall(r'<button type="button" class="sc-tab" role="tab" data-for="(\w+)" data-tab="(\w+)"[^>]*>'
                          r'<span class="sc-tab-icon" aria-hidden="true">[^<]+</span>([^<]+)</button>', html)
        # Mesaj and Ver are Konuş's ways now; Kasaba is the Ziyaretçi mode, Dünya the İnşa mode, Akış top right
        self.assertEqual(tabs, [
            ("person", "state", "Durum"), ("person", "say", "Konuş"), ("person", "rel", "İlişkiler"),
            ("person", "diary", "Günlük"), ("visitor", "order", "Sipariş"), ("visitor", "event", "Olay"),
        ])
        # each way: an icon over its word; Sesle names where the voice comes from (outside_script:
        # renderSayMode makes it "Yanında" when the owner's body stands beside the resident)
        ways = re.findall(r'data-talk="(\w+)"[^>]*><span[^>]*class="ch-icon"[^>]*>[^<]+</span><span[^>]*>([^<]+)</span></button>', html)
        self.assertEqual(ways, [("say", "Görünmeyen ses"), ("phone", "Telefon"), ("give", "Para ver")])
        self.assertNotIn('data-tab="event_cancel"', html)  # cancel = button in the open-events list
        js = render("outside_script.html")
        self.assertIn('const SEGMENT_ACTIONS = ["say", "give", "order", "event"];', js)
        # a tab click sets the select and fires its change event (fields + place list)
        pick = js.split("function pickAction(")[1].split("function updateSendState")[0]
        self.assertIn("sel.value = action;", pick)
        self.assertIn('sel.dispatchEvent(new Event("change"))', pick)
        self.assertIn('send({ type: "event_cancel", id: ev.id })', js)
        # one card at a time: the person tabs and the visitor tabs are never both shown
        css = (FRONTEND / "static_dirs" / "css" / "style.css").read_text()
        self.assertIn('.side-card[data-mode="person"] [data-for="visitor"]', css)
        self.assertIn('.side-card[data-mode="visitor"] [data-for="person"]', css)

    def test_say_goes_to_the_selected_resident_and_waits_in_the_talk_log(self):
        js = render("outside_script.html")
        self.assertIn("window.syncCard = ", js)
        self.assertIn('if (ok && type === "say") setPending(cmd.name);', js)
        self.assertIn("window.addTalkLine = ", js)  # main_script feeds resident-to-resident lines in
        self.assertIn("talkLines[name]", js)

    def test_field_label_follows_the_action(self):
        js = render("outside_script.html")
        for action, field, label in (
            ("say", "text", "Mesaj"), ("give", "amount", "Tutar"),
            ("order", "item", "Ne istersin?"), ("event", "text", "Ne oluyor?"),
        ):
            self.assertIn(f'{action}: ["{field}", "{label}"]', js)
        self.assertIn('classList.add("pp-in")', js)  # a field that appears fades in

    def test_send_is_off_until_the_town_is_started(self):
        js = render("outside_script.html")
        self.assertIn('$("outside-send").disabled = sending || !started;', js)
        self.assertIn('$("outside-hint").hidden = started;', js)
        self.assertIn("webStarted", js)
        self.assertIn("Önce kasabayı başlat", render("outside_panel.html"))
        # the submit handler refuses too, and main_script tells the panel when Başlat/Durdur flips
        self.assertIn("if (sending || typeof webStarted === \"undefined\" || !webStarted) return;", js)
        main = (FRONTEND / "templates" / "home" / "main_script.html").read_text()
        self.assertIn('if (typeof syncSendState === "function") syncSendState();', main)

    def test_sending_locks_the_button_and_waits_for_the_reply(self):
        js = render("outside_script.html")
        self.assertIn('"Gönderiliyor…"', js)
        self.assertIn("yanıt bekleniyor", js)
        # the wait line (in the Konuş log) goes when that resident's reply arrives
        self.assertIn('item.type === "reply" && pending && pending.name === item.name', js)
        self.assertIn('first(pending.name) + " yanıt bekleniyor…"', js)
        self.assertIn('if (ok && type === "say") setPending(cmd.name);', js)

    def test_empty_talk_log_points_the_way(self):
        css = (FRONTEND / "static_dirs" / "css" / "style.css").read_text()
        self.assertIn("Henüz konuşma yok. Aşağıya yazıp gönder.", css)
        self.assertIn('aria-live="polite"', render("outside_panel.html"))

    def test_start_form_lives_in_the_settings_popover_and_the_hero(self):
        home = (FRONTEND / "templates" / "home" / "home.html").read_text()
        pop = home.split('id="settings-pop"')[1].split('id="bottom-strip"')[0]
        for ident in ('id="start-base"', 'id="start-fresh"', 'id="start-budget"', 'id="start-button"'):
            self.assertIn(ident, pop)
        hero = home.split('id="start-hero"')[1].split("</div>")[0:3]
        hero = "".join(hero)
        self.assertIn('id="hero-base"', hero)
        self.assertIn('id="hero-start"', hero)

    def test_tl_wallet_uses_visitor_money(self):
        js = render("outside_script.html")
        self.assertIn("visitor.money", js)
        self.assertIn(" TL", js)
        home = (FRONTEND / "templates" / "home" / "home.html").read_text()
        self.assertRegex(home, r'id="visit-tray"[\s\S]*title="Cüzdan"[\s\S]*<span id="outside-wallet"')


class ShowPanelTest(unittest.TestCase):
    """WP28: the Olay tab's two-way choice and the show form."""

    def test_panel_has_the_two_way_choice_and_the_show_form(self):
        html = render("outside_panel.html")
        for ident in ("show-mode", "show-pane", "show-text", "show-names", "show-place",
                      "show-send", "show-msg"):
            self.assertIn(f'id="{ident}"', html)
        for label in ("Herkese duyur", "Yalnız seçtiklerim görsün", "Kim görsün", "Göster"):
            self.assertIn(label, html)
        self.assertRegex(html, r'data-show-mode="all"[^>]*aria-pressed="true"')
        self.assertRegex(html, r'data-show-mode="some"[^>]*aria-pressed="false"')
        self.assertRegex(html, r'id="show-text"[^>]*maxlength="200"')
        # the announce form stays as it was, below the choice
        self.assertLess(html.index('id="show-mode"'), html.index('class="sc-fields"'))
        self.assertIn('id="outside-text" maxlength="200"', html)

    def test_a_chip_per_resident_with_the_full_name_in_data(self):
        html = render("outside_panel.html")
        self.assertRegex(html, r'class="pp-btn small pp-pick" data-name="Ayşe Demir"[^>]*aria-pressed="false">Ayşe</button>')

    def test_script_posts_the_show_body_through_the_one_post_site(self):
        js = render("outside_script.html")
        self.assertIn('{ type: "show", text, place }', js)
        self.assertIn('{ type: "show", text, names }', js)
        self.assertEqual(js.count('method: "POST"'), 1)
        self.assertIn('showMode === "some"', js)

    def test_script_sets_the_confirmation_and_feed_line_as_text(self):
        js = render("outside_script.html")
        self.assertIn('msg.textContent = seen.length ? joinNames(seen) + " görecek"', js)
        self.assertIn("Şu an kimse görmüyor", js)
        self.assertIn('"Yalnız " + joinNames(it.seen) + " gördü"', js)
        self.assertRegex(js, r"\bshow:\s*it\s*=>")
        self.assertNotIn("innerHTML", js)

    def test_chips_and_place_exclude_each_other(self):
        js = render("outside_script.html")
        self.assertIn('$("show-place").value = ""', js)  # a chip click clears the place
        self.assertRegex(js, r'setAttribute\("aria-pressed", "false"\)')  # a place clears the chips

    def test_join_names_reads_as_turkish(self):
        js = render("outside_script.html")
        body = js.split("function joinNames(names)")[1].split("let showMode")[0]
        self.assertIn('" ve "', body)


class ShowScriptRunTest(unittest.TestCase):
    """The page script itself, run by node against a small fake DOM."""

    DRIVER = '\nconst vm = require("vm");\nconst fs = require("fs");\nconst code = fs.readFileSync(process.argv[2], "utf8").replace(/^\\s*<script[^>]*>/, "").replace(/<\\/script>\\s*$/, "");\nconst cache = {};\nclass El {\n  constructor(id) {\n    this.id = id; this.hidden = false; this.dataset = {}; this.attrs = {}; this.handlers = {};\n    this.children = []; this.value = ""; this.disabled = false; this.style = {}; this.scrollTop = 0;\n    this.scrollHeight = 0; this.offsetWidth = 0; this.tabIndex = 0; this.className = ""; this._text = "";\n    this.classList = { add() {}, remove() {}, toggle() {}, contains() { return false; } };\n  }\n  set textContent(v) { this._text = String(v); this.children = []; }\n  get textContent() { return this._text; }\n  setAttribute(k, v) { this.attrs[k] = String(v); }\n  getAttribute(k) { return this.attrs[k] === undefined ? null : this.attrs[k]; }\n  addEventListener(t, f) { (this.handlers[t] = this.handlers[t] || []).push(f); }\n  dispatchEvent(e) { for (const f of this.handlers[e.type] || []) f.call(this, e); }\n  appendChild(c) { this.children.push(c); return c; }\n  closest() { return null; }\n  focus() {}\n  querySelector() { return null; }\n}\nconst byId = id => cache[id] || (cache[id] = new El(id));\nconst seg = ["all", "some"].map(m => { const b = new El("seg-" + m); b.dataset.showMode = m; b.attrs["aria-pressed"] = String(m === "all"); return b; });\nconst tabs = ["order", "event", "feed"].map(t => { const b = new El("tab-" + t); b.dataset.tab = t; return b; });\nconst fields = new El("fields");\nbyId("outside-action").value = "say";\nconst doc = {\n  getElementById: byId,\n  createElement: () => new El("new"),\n  createTextNode: () => new El("text"),\n  querySelector: sel => sel === "#outside-form .sc-fields" ? fields : null,\n  querySelectorAll: sel => sel === "#show-mode [data-show-mode]" ? seg : sel === "#card-tabs .sc-tab" ? tabs : [],\n};\nlet feed = { run: "r", items: [], last: 0, visitor: { money: 5 }, events: [], places: ["Fırın", "Park"], shops: ["Fırın"], stats: null };\nconst sandbox = { document: doc, window: {}, CSRF_TOKEN: "t", Event: class { constructor(t) { this.type = t; } },\n  fetch: async () => ({ ok: true, status: 200, json: async () => feed }),\n  setInterval() {}, setTimeout() {}, clearTimeout() {}, console };\nvm.runInNewContext(code, sandbox);\nconst out = {};\nconst state = () => ({ mode: byId("show-mode").hidden, pane: byId("show-pane").hidden, fields: fields.hidden,\n  pressed: seg.map(b => b.attrs["aria-pressed"]) });\nconst click = b => b.handlers.click.forEach(f => f.call(b, {}));\n(async () => {\n  await new Promise(r => setImmediate(r));\n  sandbox.window.syncCard("visitor", null);\n  click(tabs[1]);                       // Olay\n  out.olay_all = state();\n  click(seg[1]);                        // Yalnız seçtiklerim görsün\n  out.olay_some = state();\n  click(tabs[0]);                       // Sipariş\n  out.order = state();\n  click(tabs[1]);\n  out.back = state();\n  click(seg[0]);\n  out.all_again = state();\n  out.place = byId("show-place").children.map(o => o.value + "|" + o.textContent);\n  console.log(JSON.stringify(out));\n})();\n'

    def test_olay_tab_choice_swaps_the_forms(self):
        import json
        import shutil
        import subprocess
        import tempfile

        node = shutil.which("node")
        if not node:
            self.skipTest("node yok")
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "page.html").write_text(render("outside_script.html"), encoding="utf-8")
            (Path(tmp) / "driver.js").write_text(self.DRIVER, encoding="utf-8")
            done = subprocess.run([node, "driver.js", "page.html"], cwd=tmp, capture_output=True,
                                  text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        got = json.loads(done.stdout.strip().splitlines()[-1])
        # hidden flags: mode = the two-way choice, pane = show form, fields = announce form (+ Gönder)
        self.assertEqual(got["olay_all"], {"mode": False, "pane": True, "fields": False, "pressed": ["true", "false"]})
        self.assertEqual(got["olay_some"], {"mode": False, "pane": False, "fields": True, "pressed": ["false", "true"]})
        self.assertTrue(got["order"]["mode"] and got["order"]["pane"])
        self.assertFalse(got["order"]["fields"])
        self.assertEqual(got["back"]["pane"], False)  # the choice was kept: "some" is still on
        self.assertEqual(got["all_again"], {"mode": False, "pane": True, "fields": False, "pressed": ["true", "false"]})
        self.assertEqual(got["place"], ["|(mekân seçme)", "Fırın|Fırın", "Park|Park"])


class DiaryPanelTest(unittest.TestCase):
    def test_card_has_the_diary_tab(self):
        html = render("outside_panel.html")
        self.assertIn("Günlük", html)
        for ident in ("diary-log", "diary-msg"):
            self.assertIn(f'id="{ident}"', html)
        self.assertNotIn('id="diary-name"', html)  # the diary is the selected resident's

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

    def test_show_stub_answers_with_the_real_body_and_nobody_seen(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "movement").mkdir()
            (Path(tmp) / "movement" / "0.json").write_text(
                '{"persona": {"A": {"movement": [1, 2]}}, "meta": {"curr_time": "x"}}'
            )
            client = replay_backend.create_app(tmp, 0).test_client()
            shown = client.post("/outside", json={"type": "show", "text": "Kırmızı kutu", "names": ["A"]})
            said = client.post("/outside", json={"type": "say", "name": "A", "text": "Merhaba"})
        self.assertEqual(shown.status_code, 200)
        body = shown.get_json()
        self.assertEqual((body["status"], body["seen"]), ("queued", []))
        self.assertTrue(body["message"])
        self.assertEqual(said.status_code, 501)  # the other actions stay refused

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
