import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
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
        getContext() {}, setPointerCapture() {},
        addEventListener(type, handler) { this["on" + type] = handler; },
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

test("old marks that still fit only need a check of the number", async () => {
  globalThis.document = {};
  globalThis.requestAnimationFrame = draw => draw();
  const panel = markedPanel();
  const { corners } = panel._st;
  Object.assign(panel._st, { step: 1, corners: null });
  panel._api = async action => action === "open"
    ? { initial: { wide_angle: true, crop: [0, 0, 1, 1], digits: 8, decimals: 3, rot90: 270, fine_deg: 1.3, corners } } : clear;
  panel._flow = "flow";
  panel.hass = {};
  await tick(5);
  const { step, wideAngle, rot90, fineDeg } = panel._st;
  assert.deepEqual({ step, wideAngle, rot90, fineDeg }, { step: 2, wideAngle: true, rot90: 270, fineDeg: 1.3 });
  assert.match(panel.$("say").innerHTML, /tap <strong>Save/);
  assert.equal(panel.$("btnSave").disabled, false);
});

test("only a clear reading can be saved, and the last wheel can be turning", async () => {
  const panel = markedPanel();
  for (const [reading, status, disabled] of [
    [{ ...clear, min_confidence: 0.8 }, /unclear/, true],
    [{ ...clear, turning: true }, /last wheel is turning/, false],
  ]) {
    panel._api = async () => reading;
    await panel._read();
    assert.match(panel.$("readingStatus").textContent, status);
    assert.equal(panel.$("btnSave").disabled, disabled);
  }
});

test("Save sends what is shown, once", async t => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const panel = markedPanel(), sent = [];
  panel._api = async (action, body) => { sent.push([action, structuredClone(body)]); return clear; };
  panel._loadImg(true);
  Object.assign(panel._st, {
    wideAngle: true, rot90: 270, fineDeg: 1.3, crop: { x: 0.1, y: 0.2, w: 0.5, h: 0.4 }, digits: 7, decimals: 1,
  });
  const marks = { wide_angle: true, corners: structuredClone(panel._st.corners), digits: 7, decimals: 1 };
  await panel._read();
  await Promise.all([panel._save(), panel._save()]);
  assert.deepEqual(sent, [
    ["recognize", marks], ["save", { ...marks, rot90: 270, fine_deg: 1.3, crop: [0.1, 0.2, 0.5, 0.4] }],
  ]);
  assert.equal(panel.$("btnSave").textContent, "Saved");
});

test("a failed Save can be tried again", async () => {
  const panel = markedPanel();
  await panel._read();
  panel._api = async () => { throw { body: { message: "Check the current reading" } }; };
  await panel._save();
  assert.match(panel.$("readingStatus").textContent, /Check the current reading/);
  assert.equal(panel.$("btnSave").textContent, "Save");
  assert.equal(panel.$("btnSave").disabled, false);
});

test("marks stay on the digits when the lens correction changes", async () => {
  const panel = markedPanel(), before = structuredClone(panel._st.corners);
  const lens = new URL("../custom_components/automatic_meter_reader/engine/wide_angle.json", import.meta.url);
  panel._st.lens = JSON.parse(readFileSync(lens));
  const near = (a, b) => assert.ok(Math.hypot(a[0] - b[0], a[1] - b[1]) < 0.5, `${a} is not ${b}`);
  await panel.$("lensCorrection").onchange({ target: { value: "wide_angle_120" } });
  near(panel._st.corners[0], [58.44, 102.75]);  // The same as in engine/picture.py
  await panel.$("lensCorrection").onchange({ target: { value: "none" } });
  panel._st.corners.forEach((corner, i) => near(corner, before[i]));
});

test("a new photo of another size needs new marks", async () => {
  const panel = markedPanel();
  panel._loadImg = wide => panel._imgs.set(wide, { width: 1600, height: 1200 });
  await panel.$("btnRetake").onclick();
  assert.equal(panel._st.corners, null);
});

test("another number of digits makes new boxes between the same taps", async () => {
  const panel = markedPanel(), sent = [];
  panel._api = async (action, body) => { sent.push([action, body]); return clear; };
  panel._st.ends = [[110, 150], [550, 150]];
  panel.$("btnDigDec").onclick();
  const [[action, { digits, corners }]] = sent;
  assert.deepEqual([action, digits], ["snap", 7]);
  assert.ok(Math.abs(corners[3][1] - corners[0][1] - 1.12 * 440 / 6) < 0.01);
  for (let i = 0; i < 5; i++) { panel.$("btnDigDec").onclick(); panel.$("btnDecInc").onclick(); }
  assert.deepEqual([panel._st.digits, panel._st.decimals], [4, 3]);
  await tick(5);
});

for (const late of ["answer", "failure"]) {
  test(`a late ${late} of the search is ignored after Start over`, async () => {
    const panel = markedPanel(), { corners } = panel._st;
    panel.$("btnClear").onclick();
    let finish;
    panel._api = () => new Promise((resolve, reject) => {
      finish = () => late === "answer" ? resolve({ found: true, corners }) : reject(new Error());
    });
    const search = panel.$("btnDetect").onclick();
    panel.$("btnClear").onclick();
    finish();
    await search;
    assert.equal(panel._st.corners, null);
    assert.equal(panel._st.banner, null);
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

test("two taps mark the digits", async () => {
  const panel = markedPanel(), canvas = panel.$("s2Canvas");
  const exact = [[90, 118], [570, 118], [570, 182], [90, 182]];
  const sent = [];
  panel._api = async (action, body) => {
    sent.push([action, structuredClone(body.corners)]);
    return action === "snap" ? { snapped: true, corners: exact } : clear;
  };
  panel.$("btnClear").onclick();
  assert.match(panel.$("say").innerHTML, /first digit/);
  for (const clientX of [110, 550]) {
    assert.equal(panel.$("btnSave").disabled, true);
    canvas.onpointerdown({ pointerId: 1, clientX, clientY: 150 });
    canvas.onpointerup({ pointerId: 1 });
  }
  await tick(5);
  const [[first, rough], [second, marks]] = sent;
  assert.deepEqual([first, second], ["snap", "recognize"]);
  // The boxes reach half a digit past the taps
  assert.ok(rough[0][0] < 110 && rough[1][0] > 550 && rough[0][1] < 150 && rough[3][1] > 150);
  assert.deepEqual(marks, exact);
  assert.match(panel.$("readingNum").textContent, /955\.629/);
  assert.equal(panel.$("btnSave").disabled, false);
});

for (const found of [true, false]) {
  test(`Find automatically ${found ? "marks the digits" : "asks to tap when it finds nothing"}`, async () => {
    const panel = markedPanel(), { corners } = panel._st;
    panel.$("btnClear").onclick();
    panel._api = async action => action === "detect" ? { found, corners } : clear;
    await panel.$("btnDetect").onclick();
    await tick(5);
    assert.deepEqual(panel._st.corners, found ? corners : null);
    assert.equal(panel.$("btnSave").disabled, !found);
    if (!found) assert.match(panel._st.banner.text, /Tap them instead/);
  });
}

test("a box drawn on the photo crops it, and a quarter turn takes it along", () => {
  const panel = markedPanel(), canvas = panel.$("s1Canvas");
  panel.$("btnBack").onclick();
  panel._view = () => ({ fw: 800, fh: 600, s2o: p => p, o2s: p => p });
  const drag = (from, to) => {
    const e = ([clientX, clientY]) => ({ pointerId: 1, isPrimary: true, clientX, clientY });
    canvas.onpointerdown(e(from));
    canvas.onpointermove(e(to));
    canvas.onpointerup(e(to));
  };
  drag([200, 150], [600, 300]);
  assert.deepEqual(panel._st.crop, { x: 0.25, y: 0.25, w: 0.5, h: 0.25 });
  const percent = () => Object.values(panel._st.crop).map(v => Math.round(v * 100));
  // Move it, then make it larger at the bottom right
  drag([400, 200], [480, 260]);
  assert.deepEqual(percent(), [35, 35, 50, 25]);
  drag([680, 360], [760, 480]);
  assert.deepEqual(percent(), [35, 35, 60, 45]);
  panel.$("btnRot90").onclick();
  assert.deepEqual(percent(), [20, 35, 45, 60]);
  panel.$("btnReset").onclick();
  assert.deepEqual(panel._st.crop, { x: 0, y: 0, w: 1, h: 1 });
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

test("horizontal scrolling leaves the zoom unchanged", () => {
  const panel = markedPanel(), canvas = panel.$("s2Canvas");
  const wheel = (deltaX, deltaY) => canvas.onwheel({ deltaX, deltaY, preventDefault() {} });
  wheel(0, -1);
  const zoom = panel._st.zoom.z;
  assert.ok(zoom > 1);
  wheel(10, 0);
  assert.equal(panel._st.zoom.z, zoom);
  wheel(0, 1);
  assert.ok(panel._st.zoom.z < zoom);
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
