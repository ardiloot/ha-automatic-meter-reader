import assert from "node:assert/strict";
import test from "node:test";
import { setTimeout as tick } from "node:timers/promises";

// Exercise the panel's own event handlers without a browser or a live camera.
let Panel;
globalThis.customElements = { get() {}, define(_, panel) { Panel = panel; } };
globalThis.ResizeObserver = class { observe() {} };
globalThis.HTMLElement = class {
  attachShadow() {
    const elements = {};
    this.shadowRoot = {
      querySelector() {}, querySelectorAll: () => [],
      getElementById: id => elements[id] ??= {
        classList: { add() {}, remove() {}, toggle() {} },
        setAttribute(k, v) { this[k] = v; },
        getContext() {}, addEventListener() {}, setPointerCapture() {},
        getBoundingClientRect: () => ({ left: 0, top: 0 }),
      },
    };
    return this.shadowRoot;
  }
};
await import("../custom_components/automatic_meter_reader/frontend/panel.js");

const clear = { text: "955.629", value: 955.629, min_confidence: 1, readable_threshold: 0.85 };

function markedPanel() {
  const panel = new Panel();
  panel._draw1 = panel._draw2 = panel._drawPreview = () => {};
  panel._view = () => ({ s2b: p => p, b2s: p => p });
  panel._loadImg = wide => panel._imgs.set(wide, { width: 800, height: 600 });
  panel._loadImg(false);
  panel._api = async () => clear;
  Object.assign(panel._st, {
    step: 2, corners: [[100, 120], [560, 135], [560, 195], [100, 200]],
  });
  return panel;
}

for (const action of ["retake", "lens change"]) {
  test(`a late response cannot replace the preview after a ${action}`, async () => {
    const panel = markedPanel();
    let finish;
    panel._api = async name => name === "recognize"
      ? new Promise(resolve => { finish = resolve; }) : { photo: "new" };
    const stale = panel._read();
    panel.$("btnBack").onclick();
    if (action === "retake") await panel.$("btnRetake").onclick();
    else await panel.$("lensCorrection").onchange({ target: { value: "wide_angle_120" } });
    panel._api = async () => ({ ...clear, text: "956.000", value: 956 });
    panel.$("btnNext").onclick();
    await tick(0);
    finish(clear);
    await stale;
    assert.match(panel.$("readingNum").textContent, /956/);
    assert.equal(panel._st.reading.value, 956);
    assert.equal(panel.$("btnSave").disabled, false);
  });
}

test("a decimal change preserves perspective and a failed read blocks Save", async () => {
  const panel = markedPanel();
  const corners = structuredClone(panel._st.corners);
  await panel._read();
  assert.equal(panel.$("btnSave").disabled, false);
  panel._api = async () => { throw new Error("Recognition failed"); };
  panel.$("btnDecDec").onclick();
  assert.deepEqual(panel._st.corners, corners);
  assert.equal(panel._st.decimals, 2);
  assert.equal(panel.$("btnSave").disabled, true);
  await tick(0);
  assert.equal(panel._st.reading, null);
  assert.equal(panel.$("btnSave").disabled, true);
  assert.match(panel.$("readingStatus").textContent, /Recognition failed/);
  assert.doesNotMatch(panel.$("say").innerHTML, /Save/);
});

test("moving the first mark does not place or read the last one", () => {
  const panel = markedPanel(), canvas = panel.$("s2Canvas");
  panel.$("btnClear").onclick();
  const first = { pointerId: 1, clientX: 100, clientY: 150 };
  const moved = { ...first, clientX: 120, clientY: 160 };
  canvas.onpointerdown(first);
  canvas.onpointerup(first);
  canvas.onpointerdown(first);
  canvas.onpointermove(moved);
  canvas.onpointerup(moved);
  assert.deepEqual(panel._st.p1, [120, 160]);
  assert.equal(panel._st.corners, null);
  assert.equal(panel.$("btnSave").disabled, true);
});

test("default box mode stretches sides, rotates around center, and moves cleanly", () => {
  const panel = markedPanel(), canvas = panel.$("s2Canvas");
  panel._view = () => ({ cw: 800, ch: 600, s2b: p => p, b2s: p => p });
  const drag = (from, to) => {
    const e = ([clientX, clientY]) => ({ pointerId: 1, isPrimary: true, pointerType: "mouse", clientX, clientY });
    canvas.onpointerdown(e(from));
    canvas.onpointermove(e(to));
    canvas.onpointerup(e(to));
  };

  panel._st.corners = [[100, 120], [500, 120], [500, 180], [100, 180]];
  // Stretch right side (frame right handle sits at x = 512, y = 150)
  drag([512, 150], [542, 165]);
  assert.deepEqual(panel._st.corners, [[100, 120], [530, 120], [530, 180], [100, 180]]);
  // Stretch top side (frame top handle sits at x = 315, y = 108)
  drag([315, 108], [325, 98]);
  assert.deepEqual(panel._st.corners, [[100, 110], [530, 110], [530, 180], [100, 180]]);
  // Move whole box by dragging inside
  drag([200, 145], [220, 165]);
  assert.deepEqual(panel._st.corners, [[120, 130], [550, 130], [550, 200], [120, 200]]);
  // Rotate 90° clockwise via the top rotate handle (center is [335, 165], handle at [335, 82])
  drag([335, 82], [418, 165]);
  const [c0, c1, c2, c3] = panel._st.corners;
  const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
  assert.ok(Math.abs(dist(c0, c1) - 430) < 0.01);
  assert.ok(Math.abs(dist(c1, c2) - 70) < 0.01);
  assert.ok(Math.abs(c0[0] - 370) < 0.5 && Math.abs(c0[1] - (-50)) < 0.5);
  clearTimeout(panel._recTimer);
});

test("side handles work smoothly on a tilted box near the edge, and touch-dragging the middle moves it", () => {
  const panel = markedPanel(), canvas = panel.$("s2Canvas");
  panel._view = () => ({ cw: 800, ch: 600, s2b: p => p, b2s: p => p });
  const drag = (from, to, pointerType = "mouse") => {
    const e = ([clientX, clientY]) => ({ pointerId: 1, isPrimary: true, pointerType, clientX, clientY });
    canvas.onpointerdown(e(from));
    canvas.onpointermove(e(to));
    canvas.onpointerup(e(to));
  };

  // Tilted ~0.4° with top-left corner at y = 2 (inside the 4 px margin)
  panel._st.corners = [[100, 2], [500, 5], [500, 65], [100, 62]];
  const leftHandle = panel._boxControls(panel._view()).edges[3].pt;
  drag(leftHandle, [leftHandle[0] - 20, leftHandle[1]]);
  assert.ok(Math.abs(panel._st.corners[0][0] - 80) < 1);
  assert.ok(Math.abs(panel._st.corners[3][0] - 80) < 1);

  // Touch-dragging the center of a phone-sized box (~30 px tall) moves it instead of stretching height
  panel._st.corners = [[100, 120], [320, 120], [320, 150], [100, 150]];
  drag([210, 135], [230, 155], "touch");
  assert.deepEqual(panel._st.corners, [[120, 140], [340, 140], [340, 170], [120, 170]]);
  clearTimeout(panel._recTimer);
});

test("the nearest corner is grabbed in free-corner mode, also when they are close together", () => {
  const panel = markedPanel(), canvas = panel.$("s2Canvas");
  panel._view = () => ({ cw: 800, ch: 600, s2b: p => p, b2s: p => p });
  const event = (x, y) => ({ pointerId: 1, isPrimary: true, pointerType: "touch", clientX: x, clientY: y });
  panel._st.corners = [[100, 120], [260, 120], [260, 140], [100, 140]];
  panel.$("btnCorners").onclick();
  assert.equal(panel.$("btnCorners")["aria-pressed"], "true");
  canvas.onpointerdown(event(90, 150));
  canvas.onpointermove(event(80, 170));
  canvas.onpointerup(event(80, 170));
  assert.deepEqual(panel._st.corners, [[100, 120], [260, 120], [260, 140], [90, 160]]);
  panel.$("btnClear").onclick();
  assert.equal(panel._st.freeCorners, false);
  clearTimeout(panel._recTimer);
});

test("a second tap right next to the first one is ignored when zoomed in", () => {
  const panel = markedPanel(), canvas = panel.$("s2Canvas");
  panel._view = () => ({ s2b: p => p.map(v => v / 4), b2s: p => p.map(v => v * 4) });
  panel.$("btnClear").onclick();
  for (const clientX of [400, 420]) {
    canvas.onpointerdown({ pointerId: 1, clientX, clientY: 400 });
    canvas.onpointerup({ pointerId: 1 });
  }
  assert.deepEqual(panel._st.p1, [100, 100]);
  assert.match(panel.$("say").innerHTML, /last digit/);
});

test("a lost connection gives a readable message", async () => {
  const panel = markedPanel();
  panel._api = async () => { throw { error: "Request error" }; };
  await panel.$("btnRetake").onclick();
  assert.match(panel.$("globalBanner").textContent, /Try again/);
});

for (const asleep of [true, false]) {
  test(`Save adds the meter when the dialog is ${asleep ? "asleep" : "awake"}`, async t => {
    t.mock.timers.enable({ apis: ["setTimeout"] });
    let closed = false;
    globalThis.window = { close() { closed = true; } };
    globalThis.location = {};
    const panel = markedPanel();
    panel._hass = { callApi: async () => {
      if (!asleep) throw { status_code: 404 };
      return { type: "create_entry" };
    } };
    await panel._read();
    await panel._save();
    assert.equal(closed, false);
    t.mock.timers.tick(1200);
    await new Promise(setImmediate);
    assert.equal(closed, !asleep);
    assert.match(location.href, /automatic_meter_reader/);
  });
}

test("fine rotation buttons step cleanly by 0.1 degrees", () => {
  const panel = markedPanel();
  panel.$("btnRot90").onclick();
  panel.$("btnRot90").onclick();
  assert.equal(panel.$("valAngle").textContent, "180°");
  panel.$("btnReset").onclick();
  panel.$("btnFineR").onclick();
  panel.$("btnFineR").onclick();
  panel.$("btnFineR").onclick();
  assert.equal(panel._st.fineDeg, 0.3);
  assert.equal(panel.$("valAngle").textContent, "0.3°");
  panel.$("btnFineL").onclick();
  panel.$("btnFineL").onclick();
  panel.$("btnFineL").onclick();
  panel.$("btnFineL").onclick();
  assert.equal(panel._st.fineDeg, -0.1);
  assert.equal(panel.$("valAngle").textContent, "−0.1°");
  clearTimeout(panel._gridTimer);
});
