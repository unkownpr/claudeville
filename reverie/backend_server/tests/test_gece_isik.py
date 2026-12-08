"""The night layer's light holes (main_script `// ---- world`, setLights), run by node: every
stamp erased out of the half-resolution night layer covers its own spot and no more. 2026-12-08:
an awake room's box was drawn at twice its size (its texture is already half-resolution, then
scaled 2x again), so at 05:00 one lit building opened a big, near-daylight rectangle reaching
over the grass to its right and below."""

import unittest

from tests.test_dunya2_sayfa import _night_curve, block, run_node

DRIVER = r"""
const vm = require("vm"), fs = require("fs");
const code = fs.readFileSync("w.js", "utf8");
const T = 32, rts = [], textures = {};
const chain = () => new Proxy({}, { get: () => () => chain() });
const rt = () => { const o = { log: [], alpha: 1 };
  for (const k of ["setOrigin", "setScale", "setDepth", "setBlendMode", "fill", "clear"])
    o[k] = (...a) => { o.log.push([k, ...a]); return o; };
  // what a Phaser RenderTexture draws for an image: origin, its own scale, the frame size
  const rect = (i, x, y) => { const w = i.width * i.sx, h = i.height * i.sy;
    return [x - i.ox * w, y - i.oy * h, w, h]; };
  o.erase = (i, x, y) => { o.log.push(["erase", i.key, rect(i, x, y)]); return o; };
  o.draw = (i, x, y) => { o.log.push(["draw", i.key, rect(i, x, y)]); return o; };
  o.setAlpha = (a) => { o.alpha = a; return o; };
  o.texture = { setFilter() {} };
  return o; };
const img = (key) => { const [w, h] = textures[key] || [256, 256];
  const i = { key, width: w, height: h, sx: 1, sy: 1, ox: 0.5, oy: 0.5 };
  i.setOrigin = (x, y) => { i.ox = x; i.oy = y === undefined ? x : y; return i; };
  i.setScale = (s, t) => { i.sx = s; i.sy = t === undefined ? s : t; return i; };
  i.setAlpha = () => i; i.setTint = () => i; i.destroy = () => {}; return i; };
const sb = {
  tile_width: T, mapBounds: { width: 140 * T, height: 100 * T }, NIGHT_DEPTH: 2.5, LABEL_DEPTH: 4,
  nightOverlay: null, zoomLevel: 1, console,
  Phaser: { BlendModes: { ADD: 1 }, Textures: { FilterMode: { LINEAR: 1 } } },
  document: { getElementById: () => null, querySelector: () => null, createElement: () => ({}) },
  gameScene: {
    add: { graphics: () => chain(), renderTexture: () => { const o = rt(); rts.push(o); return o; },
      text: () => { const o = { setOrigin() { return o; }, setDepth() { return o; }, setVisible() { return o; }, destroy() {} }; return o; } },
    make: { image: (cfg) => img(cfg.key) },
    textures: { exists: (k) => k in textures, remove: (k) => { delete textures[k]; },
      createCanvas: (k, w, h) => { textures[k] = [w, h]; return { getContext: () => chain(), refresh() {} }; } },
  },
};
vm.runInNewContext(code + "\n;this.api = { setWorld, makeNightLayers };", sb);
sb.api.makeNightLayers(sb.gameScene, 140 * T, 100 * T);
const [night, glow] = rts;
sb.api.setWorld({ blocks: [], breaks: [], props: [], lights: [[5, 6, 2]], rooms: [[10, 10, 14, 12]], now: null });
console.log(JSON.stringify({
  scale: night.log.find(c => c[0] === "setScale")[1],
  erased: night.log.filter(c => c[0] === "erase").map(c => [c[1], c[2]]),
  glowed: glow.log.filter(c => c[0] === "draw").map(c => [c[1], c[2]]),
}));
"""


class NightLightStampTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.g = run_node(DRIVER, {"w.js": block("world") + _night_curve()})

    def _box(self, layer, key_prefix):
        rects = [r for k, r in self.g[layer] if k.startswith(key_prefix)]
        self.assertEqual(len(rects), 1, self.g[layer])
        return rects[0]

    def test_a_lit_room_opens_its_box_plus_the_rim_only(self):
        res, tile = self.g["scale"], 32
        pad = tile * 1.2
        # room tiles 10..14 x 10..12, in the night layer's (half-resolution) pixels
        want = [(10 * tile - pad) / res, (10 * tile - pad) / res, (5 * tile + 2 * pad) / res, (3 * tile + 2 * pad) / res]
        for layer in ("erased", "glowed"):
            x, y, w, h = self._box(layer, "cv-room-")
            self.assertAlmostEqual(x, want[0], delta=1, msg=layer)
            self.assertAlmostEqual(y, want[1], delta=1, msg=layer)
            self.assertLessEqual(w, want[2] + 1, layer)   # not twice as wide
            self.assertLessEqual(h, want[3] + 1, layer)
            self.assertGreaterEqual(w, want[2] - 1, layer)
            self.assertGreaterEqual(h, want[3] - 1, layer)

    def test_a_lamp_opens_a_circle_of_its_reach(self):
        res, tile = self.g["scale"], 32
        size = (2 + 1.5) * 2 * tile / res
        cx, cy = (5 * tile + tile / 2) / res, (6 * tile + tile / 2) / res
        for layer in ("erased", "glowed"):
            x, y, w, h = self._box(layer, "cv-light")
            self.assertAlmostEqual(w, size, places=3)
            self.assertAlmostEqual(h, size, places=3)
            self.assertAlmostEqual(x + w / 2, cx, places=3)
            self.assertAlmostEqual(y + h / 2, cy, places=3)


if __name__ == "__main__":
    unittest.main()
