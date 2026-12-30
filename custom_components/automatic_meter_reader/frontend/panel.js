/* Meter setup page for Home Assistant, in two steps.
 * 1. Photo: lens correction, rotation and crop, all optional.
 * 2. Digits: tap the first and the last digit, check the number, save.
 */

const ASPECT = 20 / 32;
const DEFAULT_HEIGHT_RATIO = 1.12;
const GREEN = "#00dc50", YELLOW = "#ffc107", RED = "#ff503c", BLUE = "#009ac7";
const METERS_URL = "/config/integrations/integration/automatic_meter_reader";
const HANDLE = 12; // Handles sit this far outside the row, so that they never cover a digit
const ROTATE_STEM = 36;

const STYLE = `
  :host {
    display: flex; flex-direction: column;
    height: calc(100vh - var(--safe-area-inset-y, 0px)); height: calc(100dvh - var(--safe-area-inset-y, 0px));
    overflow: auto;
    background: var(--primary-background-color, #fafafa); color: var(--primary-text-color, #141414);
    font: var(--ha-font-size-m, 14px)/1.4 var(--ha-font-family-body, Roboto, -apple-system, sans-serif);
    -webkit-font-smoothing: var(--ha-font-smoothing, antialiased);
  }
  * { box-sizing: border-box; }
  .hidden { display: none !important; }
  a { color: var(--primary-color, #009ac7); }

  .header {
    flex: none; min-height: var(--header-height, 56px); padding: 0 16px;
    display: flex; align-items: center;
    background: var(--app-header-background-color, var(--sidebar-background-color, #fff));
    color: var(--app-header-text-color, var(--primary-text-color, #141414));
    border-bottom: var(--app-header-border-bottom, 1px solid var(--divider-color, #e0e0e0));
  }
  .header-inner { width: 100%; max-width: 780px; margin: 0 auto; display: flex; align-items: center; justify-content: space-between; gap: 12px; }
  .header h1 { margin: 0; font-size: var(--ha-font-size-xl, 20px); font-weight: var(--ha-font-weight-normal, 400); white-space: nowrap; }

  .app {
    width: 100%; max-width: 780px; flex: 1 1 0; min-height: 520px; margin: 0 auto; display: flex; flex-direction: column; gap: 12px;
    padding: 16px;
  }

  .steps { display: flex; align-items: center; gap: 10px; font-weight: var(--ha-font-weight-medium, 500); color: var(--secondary-text-color, #5e5e5e); }
  .steps span { display: inline-flex; align-items: center; gap: 7px; white-space: nowrap; }
  .steps b { width: 22px; height: 22px; border-radius: 50%; display: grid; place-items: center; font-size: var(--ha-font-size-s, 12px); font-weight: var(--ha-font-weight-medium, 500); background: var(--ha-color-fill-neutral-normal-resting, var(--divider-color, #e0e0e0)); }
  .steps i { width: 24px; height: 1px; background: var(--divider-color, #e0e0e0); }
  .steps .active { color: var(--primary-text-color, #141414); }
  .steps .active b { background: var(--primary-color, #009ac7); color: var(--ha-color-on-primary-loud, var(--text-primary-color, #fff)); }
  .steps .done b { background: color-mix(in srgb, var(--success-color, #43a047) 16%, transparent); color: var(--success-color, #43a047); }

  .card {
    flex: 0 1 auto; min-height: 0; max-height: 100%; display: flex; flex-direction: column; overflow: hidden;
    border-radius: var(--ha-card-border-radius, var(--ha-border-radius-lg, 12px));
    background: var(--ha-card-background, var(--card-background-color, #fff));
    border: var(--ha-card-border-width, 1px) solid var(--ha-card-border-color, var(--divider-color, #e0e0e0));
    box-shadow: var(--ha-card-box-shadow, none);
  }
  .say { display: flex; align-items: center; justify-content: space-between; gap: 8px; min-height: 52px; padding: 6px 10px 6px 16px; font-size: var(--ha-font-size-l, 16px); }
  .say > span { flex: 1; }
  .say button { flex: none; height: 36px; padding: 0 12px; }
  .stage-wrap { position: relative; flex: 0 1 auto; height: 420px; min-height: 140px; background: #0e1318; }
  canvas.stage { position: absolute; inset: 0; width: 100%; height: 100%; touch-action: none; user-select: none; -webkit-user-select: none; }
  .foot { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 12px 16px; border-top: 1px solid var(--divider-color, #e0e0e0); }

  button {
    appearance: none; min-width: 40px; height: 40px; padding: 0 16px; border: 1px solid transparent;
    border-radius: var(--ha-border-radius-pill, 9999px); cursor: pointer; white-space: nowrap;
    background: var(--ha-color-fill-neutral-normal-resting, rgba(0, 0, 0, 0.06));
    color: var(--primary-text-color, #141414);
    font: inherit; font-size: var(--ha-font-size-m, 14px); font-weight: var(--ha-font-weight-action, 500);
    transition: background 120ms ease, color 120ms ease, border-color 120ms ease;
  }
  button:hover:not(:disabled) { background: var(--ha-color-fill-neutral-normal-hover, rgba(0, 0, 0, 0.1)); }
  button:active:not(:disabled) { background: var(--ha-color-fill-neutral-normal-active, rgba(0, 0, 0, 0.14)); }
  button:focus-visible { outline: 2px solid var(--primary-color, #009ac7); outline-offset: 2px; }
  button:disabled { opacity: 0.45; cursor: default; }
  button.text { background: transparent; color: var(--primary-color, #009ac7); }
  button.text:hover:not(:disabled) { background: var(--ha-color-fill-primary-quiet-hover, color-mix(in srgb, var(--primary-color, #009ac7) 10%, transparent)); }
  button.toggle {
    background: var(--ha-color-fill-neutral-quiet-resting, transparent);
    border-color: var(--divider-color, #e0e0e0); color: var(--secondary-text-color, #5e5e5e);
  }
  button.toggle:hover:not(:disabled) { background: var(--ha-color-fill-neutral-normal-resting, rgba(0, 0, 0, 0.06)); color: var(--primary-text-color, #141414); }
  button.toggle.active {
    background: var(--ha-color-fill-primary-normal-resting, color-mix(in srgb, var(--primary-color, #009ac7) 14%, transparent));
    border-color: color-mix(in srgb, var(--primary-color, #009ac7) 45%, transparent);
    color: var(--ha-color-on-primary-normal, var(--primary-color, #009ac7));
  }
  button.toggle.active:hover:not(:disabled) { background: var(--ha-color-fill-primary-normal-hover, color-mix(in srgb, var(--primary-color, #009ac7) 20%, transparent)); }
  button.round { width: 36px; min-width: 36px; height: 36px; padding: 0; font-size: 18px; }
  button.primary {
    height: 40px; padding: 0 24px; font-weight: var(--ha-font-weight-action, 500);
    background: var(--ha-color-fill-primary-loud-resting, var(--primary-color, #009ac7));
    color: var(--ha-color-on-primary-loud, var(--text-primary-color, #fff));
  }
  button.primary:hover:not(:disabled) { background: var(--ha-color-fill-primary-loud-hover, var(--primary-color, #009ac7)); }
  button.primary:active:not(:disabled) { background: var(--ha-color-fill-primary-loud-active, var(--primary-color, #009ac7)); }

  .tools { display: flex; flex-wrap: wrap; align-items: center; gap: 10px 24px; padding: 12px 16px; }
  .tool { display: flex; align-items: center; gap: 8px; }
  .tool .name { font-weight: var(--ha-font-weight-medium, 500); font-size: var(--ha-font-size-m, 14px); color: var(--primary-text-color, #141414); }
  .tool.rotate { flex: 1 1 320px; min-width: 0; }
  .tool.rotate button:not(.round) { height: 36px; padding: 0 12px; }
  .tool.crop { flex-basis: 100%; font-size: var(--ha-font-size-m, 14px); color: var(--secondary-text-color, #5e5e5e); }
  select {
    appearance: none; height: 36px; padding: 0 34px 0 12px; cursor: pointer;
    border-radius: var(--ha-border-radius-md, 8px); border: 1px solid var(--divider-color, #e0e0e0);
    background: var(--ha-color-form-background, var(--input-fill-color, #f5f5f5))
      url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='12' viewBox='0 0 12 12'%3E%3Cpath fill='none' stroke='%23888' stroke-width='1.8' stroke-linecap='round' stroke-linejoin='round' d='M2.5 4.5 6 8l3.5-3.5'/%3E%3C/svg%3E")
      no-repeat right 12px center;
    color: var(--primary-text-color, #141414); font: inherit; font-size: var(--ha-font-size-m, 14px);
    transition: background-color 120ms ease, border-color 120ms ease;
  }
  select:hover:not(:disabled) { background-color: var(--ha-color-form-background-hover, var(--secondary-background-color, #ebebeb)); }
  select:focus-visible { outline: 2px solid var(--primary-color, #009ac7); outline-offset: 1px; }
  select option { background: var(--card-background-color, #fff); color: var(--primary-text-color, #141414); }

  input[type="range"] { appearance: none; flex: 1; min-width: 60px; height: 36px; margin: 0; background: transparent; cursor: pointer; }
  input[type="range"]:focus-visible { outline: none; }
  input[type="range"]::-webkit-slider-runnable-track { height: 4px; border-radius: 999px; background: var(--ha-color-fill-neutral-normal-resting, var(--divider-color, #d9dae0)); }
  input[type="range"]::-webkit-slider-thumb {
    appearance: none; width: 18px; height: 18px; margin-top: -7px; border-radius: 50%; border: none;
    background: var(--primary-color, #009ac7); box-shadow: 0 1px 3px rgba(0, 0, 0, 0.28); transition: transform 100ms ease;
  }
  input[type="range"]:hover::-webkit-slider-thumb { transform: scale(1.12); }
  input[type="range"]:focus-visible::-webkit-slider-thumb { box-shadow: 0 0 0 4px color-mix(in srgb, var(--primary-color, #009ac7) 28%, transparent); }
  input[type="range"]::-moz-range-track { height: 4px; border-radius: 999px; border: none; background: var(--ha-color-fill-neutral-normal-resting, var(--divider-color, #d9dae0)); }
  input[type="range"]::-moz-range-thumb {
    width: 18px; height: 18px; border-radius: 50%; border: none;
    background: var(--primary-color, #009ac7); box-shadow: 0 1px 3px rgba(0, 0, 0, 0.28); transition: transform 100ms ease;
  }
  input[type="range"]:hover::-moz-range-thumb { transform: scale(1.12); }
  .angle { min-width: 56px; text-align: right; font-weight: var(--ha-font-weight-medium, 500); font-variant-numeric: tabular-nums; }

  /* As high when empty as with a result, so that the photo never moves */
  .result { min-height: 200px; padding: 12px 16px; display: flex; flex-direction: column; gap: 10px; }
  #notMarked { margin: auto; display: grid; justify-items: center; gap: 10px; text-align: center; }
  #rectCanvas { display: block; width: 100%; height: 112px; border-radius: var(--ha-border-radius-md, 8px); }
  .numbers { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px 16px; min-height: 54px; }
  .number { font-size: 28px; font-weight: var(--ha-font-weight-bold, 700); line-height: 1.1; font-variant-numeric: tabular-nums; }
  .number small { font-size: var(--ha-font-size-m, 14px); font-weight: var(--ha-font-weight-medium, 500); color: var(--secondary-text-color, #5e5e5e); }
  .status { font-size: var(--ha-font-size-m, 14px); font-weight: var(--ha-font-weight-medium, 500); color: var(--secondary-text-color, #5e5e5e); }
  .good { color: var(--success-color, #43a047); }
  .warn { color: var(--warning-color, #ffa600); }
  .bad { color: var(--error-color, #db4437); }
  .counts { display: flex; gap: 18px; }
  .count { display: flex; align-items: center; gap: 6px; font-size: var(--ha-font-size-m, 14px); font-weight: var(--ha-font-weight-medium, 500); color: var(--primary-text-color, #141414); }
  .count b { min-width: 22px; text-align: center; font-weight: var(--ha-font-weight-medium, 500); font-variant-numeric: tabular-nums; }

  .banner { padding: 10px 14px; border-radius: var(--ha-border-radius-md, 8px); background: color-mix(in srgb, var(--primary-color, #009ac7) 14%, transparent); }
  .banner.error { background: color-mix(in srgb, var(--error-color, #db4437) 14%, transparent); color: var(--error-color, #db4437); }

  @media (max-width: 600px) {
    .header { padding-left: 12px; padding-right: 12px; }
    .header h1 { font-size: 18px; }
    .app { gap: 8px; padding: 10px 8px; }
    .tool.lens { flex-basis: 100%; justify-content: space-between; }
    .tool.rotate { gap: 6px; }
    .tool.rotate .name { display: none; }
    .result { min-height: 214px; gap: 6px; padding-bottom: 8px; }
    #rectCanvas { height: 78px; }
    .numbers { gap: 4px; }
    .numbers > div:first-child { flex-basis: 100%; min-height: 68px; }
    .counts { flex-basis: 100%; justify-content: space-between; gap: 8px; }
  }
`;

const HTML = `
  <header class="header">
    <div class="header-inner">
      <h1>Set up meter</h1>
      <div class="steps"><span id="nav1"><b>1</b>Photo</span><i></i><span id="nav2"><b>2</b>Digits</span></div>
    </div>
  </header>
  <div class="app">
    <div class="banner" id="globalBanner">Loading…</div>

    <section class="card hidden" id="step1">
      <div class="say">
        <span>Straighten or crop the photo if needed, then tap <strong>Next</strong>.</span>
        <button class="text hidden" id="btnReset" type="button">Reset</button>
      </div>
      <div class="stage-wrap"><canvas class="stage" id="s1Canvas"></canvas></div>
      <div class="tools">
        <label class="tool lens"><span class="name">Lens correction</span>
          <select id="lensCorrection">
            <option value="none">None</option>
            <option value="wide_angle_120">Wide-angle (120°)</option>
          </select>
        </label>
        <div class="tool rotate"><span class="name">Rotate</span>
          <button id="btnRot90" type="button" aria-label="Rotate 90 degrees">↻ 90°</button>
          <button class="round" id="btnFineL" type="button" aria-label="Rotate 0.1 degree left">−</button>
          <input type="range" id="rangeFine" min="-45" max="45" step="0.1" value="0" aria-label="Rotate">
          <button class="round" id="btnFineR" type="button" aria-label="Rotate 0.1 degree right">+</button>
          <span class="angle" id="valAngle">0°</span>
        </div>
        <div class="tool crop"><span class="name">Crop</span><span>Draw a box around the digits.</span></div>
      </div>
      <div class="foot">
        <button id="btnRetake" type="button">New photo</button>
        <button class="primary" id="btnNext" type="button">Next</button>
      </div>
    </section>

    <section class="card hidden" id="step2">
      <div class="say">
        <span id="say" aria-live="polite"></span>
        <button class="text hidden" id="btnClear" type="button">Start over</button>
      </div>
      <div class="stage-wrap"><canvas class="stage" id="s2Canvas"></canvas></div>
      <div class="result">
        <div id="notMarked">
          <span class="warn" id="note"></span>
          <button id="btnDetect" type="button">Find automatically</button>
        </div>
        <canvas class="hidden" id="rectCanvas"></canvas>
        <div class="numbers hidden" id="numbers">
          <div>
            <div class="number"><span id="readingNum"></span> <small id="readingUnit"></small></div>
            <div class="status" id="readingStatus" aria-live="polite"></div>
          </div>
          <div class="counts">
            <div class="count">Digits
              <button class="round" id="btnDigDec" type="button" aria-label="Fewer digits">−</button><b id="valDig"></b>
              <button class="round" id="btnDigInc" type="button" aria-label="More digits">+</button>
            </div>
            <div class="count">Decimals
              <button class="round" id="btnDecDec" type="button" aria-label="Fewer decimals">−</button><b id="valDec"></b>
              <button class="round" id="btnDecInc" type="button" aria-label="More decimals">+</button>
            </div>
          </div>
        </div>
      </div>
      <div class="foot">
        <button id="btnBack" type="button">Back</button>
        <button class="toggle hidden" id="btnCorners" type="button" aria-pressed="false">Free corners</button>
        <button class="primary" id="btnSave" type="button" disabled>Save</button>
      </div>
    </section>
  </div>
`;

// ---- 2D projective math ----
function solveH(dst, src) {
  const A = [], b = [];
  for (let i = 0; i < 4; i++) {
    const [xd, yd] = dst[i], [xs, ys] = src[i];
    A.push([xd, yd, 1, 0, 0, 0, -xs * xd, -xs * yd]); b.push(xs);
    A.push([0, 0, 0, xd, yd, 1, -ys * xd, -ys * yd]); b.push(ys);
  }
  for (let col = 0; col < 8; col++) {
    let p = col;
    for (let r = col + 1; r < 8; r++) if (Math.abs(A[r][col]) > Math.abs(A[p][col])) p = r;
    if (Math.abs(A[p][col]) < 1e-10) return null;
    [A[col], A[p]] = [A[p], A[col]]; [b[col], b[p]] = [b[p], b[col]];
    const d = A[col][col];
    for (let j = col; j < 8; j++) A[col][j] /= d;
    b[col] /= d;
    for (let r = 0; r < 8; r++) {
      if (r === col) continue;
      const f = A[r][col];
      for (let j = col; j < 8; j++) A[r][j] -= f * A[col][j];
      b[r] -= f * b[col];
    }
  }
  return b;
}

const applyH = (H, x, y) => {
  const w = H[6] * x + H[7] * y + 1;
  return [(H[0] * x + H[1] * y + H[2]) / w, (H[3] * x + H[4] * y + H[5]) / w];
};

const distance = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
const between = (value, low, high) => Math.max(low, Math.min(high, value));

function cornersFromEnds(p1, p2, digits, hr = DEFAULT_HEIGHT_RATIO) {
  const dx = p2[0] - p1[0], dy = p2[1] - p1[1], span = Math.hypot(dx, dy);
  if (span < 10) return null;
  const h = (span / Math.max(digits - 1, 1)) * hr, w = h * ASPECT;
  const ux = dx / span, uy = dy / span, vx = -uy, vy = ux;
  const cx = (p1[0] + p2[0]) / 2, cy = (p1[1] + p2[1]) / 2, hu = span / 2 + w / 2, hv = h / 2;
  return [
    [cx - hu * ux - hv * vx, cy - hu * uy - hv * vy],
    [cx + hu * ux - hv * vx, cy + hu * uy - hv * vy],
    [cx + hu * ux + hv * vx, cy + hu * uy + hv * vy],
    [cx - hu * ux + hv * vx, cy - hu * uy + hv * vy],
  ];
}

function rectLayout(corners, digits) {
  const qw = Math.max(16, (distance(corners[0], corners[1]) + distance(corners[3], corners[2])) / 2);
  const qh = Math.max(10, (distance(corners[0], corners[3]) + distance(corners[1], corners[2])) / 2);
  const regH = 64, regW = Math.max(regH * 1.5, regH * (qw / qh)), digitW = regH * ASPECT;
  const pitch = (regW - digitW) / Math.max(digits - 1, 1);
  const padX = Math.max(digitW * 1.5, pitch * 1.4), padY = regH * 1.15;
  return {
    regW, regH, digitW, pitch, padX, padY,
    outW: Math.max(64, Math.round(regW + 2 * padX)),
    outH: Math.max(64, Math.round(regH + 2 * padY)),
    dstQuad: [[padX, padY], [padX + regW, padY], [padX + regW, padY + regH], [padX, padY + regH]],
  };
}

function inPoly(pt, poly) {
  let inside = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i], [xj, yj] = poly[j];
    if (((yi > pt[1]) !== (yj > pt[1])) && pt[0] < ((xj - xi) * (pt[1] - yi)) / (yj - yi + 1e-9) + xi) inside = !inside;
  }
  return inside;
}

function quadAxes(corners) {
  const mT = [(corners[0][0] + corners[1][0]) / 2, (corners[0][1] + corners[1][1]) / 2];
  const mB = [(corners[3][0] + corners[2][0]) / 2, (corners[3][1] + corners[2][1]) / 2];
  const mL = [(corners[0][0] + corners[3][0]) / 2, (corners[0][1] + corners[3][1]) / 2];
  const mR = [(corners[1][0] + corners[2][0]) / 2, (corners[1][1] + corners[2][1]) / 2];
  const w = Math.hypot(mR[0] - mL[0], mR[1] - mL[1]) || 1;
  const u = [(mR[0] - mL[0]) / w, (mR[1] - mL[1]) / w];
  let v = [-u[1], u[0]];
  if ((mB[0] - mT[0]) * v[0] + (mB[1] - mT[1]) * v[1] < 0) v = [-v[0], -v[1]];
  const h = Math.abs((mB[0] - mT[0]) * v[0] + (mB[1] - mT[1]) * v[1]) || 1;
  return { u, v, w, h, center: [(mT[0] + mB[0]) / 2, (mT[1] + mB[1]) / 2] };
}

class MeterReaderPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" }).innerHTML = `<style>${STYLE}</style>${HTML}`;
    this.$ = (id) => this.shadowRoot.getElementById(id);
    this._s1 = this.$("s1Canvas"); this._s1Ctx = this._s1.getContext("2d");
    this._s2 = this.$("s2Canvas"); this._s2Ctx = this._s2.getContext("2d");
    this._rect = this.$("rectCanvas"); this._rectCtx = this._rect.getContext("2d");
    this._imgs = new Map(); this._ptrs = new Map();
    this._pinch = this._d1 = this._d2 = this._hover = this._recTimer = null;

    this._st = {
      step: 1, wideAngle: false, rot90: 0, fineDeg: 0, grid: false,
      crop: { x: 0, y: 0, w: 1, h: 1 }, zoom: { z: 1, x: 0, y: 0 },
      unit: "", digits: 8, decimals: 3, lens: null,
      p1: null, ends: null, corners: null, freeCorners: false,
      ver: 0, reading: null, detecting: false, saving: false, saved: false, banner: null,
    };

    this._wireControls();
    this._wireStage1();
    this._wireStage2();
    const resized = new ResizeObserver(() => this._redraw());
    for (const stage of this.shadowRoot.querySelectorAll(".stage-wrap")) resized.observe(stage);
  }

  set hass(hass) { this._hass = hass; this._start(); }

  set route(route) {
    this._flow = route.path.split("/")[1];
    if (!this._flow) this._leave("Open this page from the Automatic Meter Reader setup dialog.");
    this._start();
  }

  async _start() {
    if (this._started || !this._hass || !this._flow) return;
    this._started = true;
    document.title = "Set up meter – Home Assistant";
    try {
      const data = await this._api("open");
      const st = this._st;
      st.unit = data.unit; st.digits = data.digits; st.decimals = data.decimals; st.lens = data.lens;
      if (data.initial) {
        const init = data.initial;
        st.wideAngle = init.wide_angle; st.rot90 = init.rot90; st.fineDeg = init.fine_deg;
        st.crop = { x: init.crop[0], y: init.crop[1], w: init.crop[2], h: init.crop[3] }; st.digits = init.digits; st.decimals = init.decimals;
        st.corners = init.corners;
        // The marks still fit, so only the number has to be checked
        if (st.corners) st.step = 2;
      }
      await this._loadImg(st.wideAngle, data.photo);
      this.$("globalBanner").classList.add("hidden");
      this._syncUI();
      requestAnimationFrame(() => this._queueRead());
    } catch (err) { this._err(err); }
  }

  _api(action, body = {}) { return this._hass.callApi("POST", `automatic_meter_reader/${this._flow}/${action}`, body); }

  _err(err) {
    if (err?.status_code === 404) { this._leave("The setup dialog was closed."); return; }
    const b = this.$("globalBanner");
    b.className = "banner error";
    b.textContent = err?.body?.message || err?.message || "Something went wrong. Try again.";
  }

  _leave(why) {
    this.shadowRoot.querySelector(".app").innerHTML =
      `<div class="card" style="padding:18px;"><h1>Set up meter</h1><p>${why} Go to <a href="${METERS_URL}">Automatic Meter Reader</a> to start again.</p></div>`;
  }

  async _loadImg(wide, b64) {
    const img = new Image(); img.src = `data:image/jpeg;base64,${b64}`; await img.decode();
    const off = document.createElement("canvas"); off.width = img.naturalWidth; off.height = img.naturalHeight;
    const ctx = off.getContext("2d", { willReadFrequently: true }); ctx.drawImage(img, 0, 0);
    this._imgs.set(wide, { img, width: off.width, height: off.height, pixels: ctx.getImageData(0, 0, off.width, off.height).data });
  }

  _img() { return this._imgs.get(this._st.wideAngle); }

  _cropped() { const c = this._st.crop; return c.x > 0.005 || c.y > 0.005 || c.w < 0.995 || c.h < 0.995; }

  _bend([px, py], w, h) {
    const { camera_matrix: cam, new_camera_matrix: tgt, distortion: [k1, k2, p1, p2, k3] } = this._st.lens;
    const sx = w / 800, sy = h / 600;
    const x = (px / sx - 0.5 - tgt[0][2]) / tgt[0][0], y = (py / sy - 0.5 - tgt[1][2]) / tgt[1][1];
    const r2 = x * x + y * y, rad = 1 + r2 * (k1 + r2 * (k2 + r2 * k3));
    return [
      ((x * rad + 2 * p1 * x * y + p2 * (r2 + 2 * x * x)) * cam[0][0] + cam[0][2] + 0.5) * sx,
      ((y * rad + p1 * (r2 + 2 * y * y) + 2 * p2 * x * y) * cam[1][1] + cam[1][2] + 0.5) * sy,
    ];
  }

  _unbend(raw, w, h) {
    let est = [...raw];
    for (let i = 0; i < 7; i++) {
      const m = this._bend(est, w, h);
      est[0] += (raw[0] - m[0]) * 0.85; est[1] += (raw[1] - m[1]) * 0.85;
    }
    return est;
  }

  _remapMarks(toWide) {
    const im = this._img(), st = this._st;
    if (!im || !st.lens) return;
    const fn = (pt) => toWide ? this._unbend(pt, im.width, im.height) : this._bend(pt, im.width, im.height);
    if (st.p1) st.p1 = fn(st.p1);
    if (st.ends) st.ends = st.ends.map(fn);
    if (st.corners) st.corners = st.corners.map(fn);
  }

  _orientSize(im) { return this._st.rot90 % 180 ? { fw: im.height, fh: im.width } : { fw: im.width, fh: im.height }; }

  _baseToOr([px, py], im) {
    const { fw, fh } = this._orientSize(im), rad = ((this._st.rot90 + this._st.fineDeg) * Math.PI) / 180;
    const c = Math.cos(rad), s = Math.sin(rad), dx = px - im.width / 2, dy = py - im.height / 2;
    return [fw / 2 + dx * c - dy * s, fh / 2 + dx * s + dy * c];
  }

  _orToBase([vx, vy], im) {
    const { fw, fh } = this._orientSize(im), rad = ((this._st.rot90 + this._st.fineDeg) * Math.PI) / 180;
    const c = Math.cos(rad), s = Math.sin(rad), dx = vx - fw / 2, dy = vy - fh / 2;
    return [im.width / 2 + dx * c + dy * s, im.height / 2 - dx * s + dy * c];
  }

  _view(canvas, zoom = { z: 1, x: 0, y: 0 }) {
    const im = this._img(), st = this._st;
    if (!im) return null;
    const { fw, fh } = this._orientSize(im), rad = ((st.rot90 + st.fineDeg) * Math.PI) / 180;
    // Without a crop, show all of a turned photo
    const c = Math.abs(Math.cos(rad)), s = Math.abs(Math.sin(rad)), w = im.width * c + im.height * s, h = im.width * s + im.height * c;
    const cropped = canvas === this._s2 && this._cropped();
    const win = cropped ? { x: st.crop.x * fw, y: st.crop.y * fh, w: st.crop.w * fw, h: st.crop.h * fh } : { x: (fw - w) / 2, y: (fh - h) / 2, w, h };
    const cw = canvas.clientWidth || 640, ch = canvas.clientHeight || 480;
    const scale = Math.min(cw / win.w, ch / win.h) * zoom.z;
    const mx = Math.max(0, (win.w * scale - cw) / 2 + cw * 0.25), my = Math.max(0, (win.h * scale - ch) / 2 + ch * 0.25);
    if (zoom.z > 1) { zoom.x = between(zoom.x, -mx, mx); zoom.y = between(zoom.y, -my, my); }
    const wcx = win.x + win.w / 2, wcy = win.y + win.h / 2, scx = cw / 2 + zoom.x, scy = ch / 2 + zoom.y, self = this;
    return {
      cw, ch, fw, fh, im, win, scale, rad, cropped,
      o2s([vx, vy]) { return [scx + (vx - wcx) * scale, scy + (vy - wcy) * scale]; },
      s2o([sx, sy]) { return [wcx + (sx - scx) / scale, wcy + (sy - scy) / scale]; },
      b2s(pt) { return this.o2s(self._baseToOr(pt, im)); },
      s2b(pt) { return self._orToBase(this.s2o(pt), im); },
    };
  }

  _drawBase(ctx, t) {
    ctx.save();
    if (t.cropped) {
      const [x0, y0] = t.o2s([t.win.x, t.win.y]);
      ctx.beginPath(); ctx.rect(x0, y0, t.win.w * t.scale, t.win.h * t.scale); ctx.clip();
    }
    const [cx, cy] = t.o2s([t.fw / 2, t.fh / 2]);
    ctx.translate(cx, cy); ctx.scale(t.scale, t.scale); ctx.rotate(t.rad);
    ctx.drawImage(t.im.img, -t.im.width / 2, -t.im.height / 2);
    ctx.restore();
  }

  _digitColor(i) {
    const r = this._st.reading;
    if (!r) return YELLOW;
    if (i === this._st.digits - 1 && r.turning) return YELLOW;
    return r.confidences[i] >= (r.readable_threshold || 0.85) ? GREEN : RED;
  }

  _redraw() {
    if (this._st.step === 1) this._draw1();
    else { this._draw2(); if (this._st.corners) this._drawPreview(); }
  }

  _fitCanvas(c, ctx) {
    const cw = c.clientWidth, ch = c.clientHeight, dpr = Math.min(devicePixelRatio || 1, 2);
    if (!cw || !ch) return false;
    if (c.width !== Math.round(cw * dpr) || c.height !== Math.round(ch * dpr)) {
      c.width = Math.round(cw * dpr); c.height = Math.round(ch * dpr);
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, cw, ch);
    return true;
  }

  _accent() {
    return getComputedStyle(this).getPropertyValue("--primary-color").trim() || BLUE;
  }

  _drawHandle(ctx, [x, y], active, accent) {
    ctx.beginPath(); ctx.arc(x, y, active ? 10 : 8, 0, Math.PI * 2);
    ctx.fillStyle = active ? "#fff" : accent; ctx.fill();
    ctx.strokeStyle = active ? accent : "#fff"; ctx.lineWidth = 2.5; ctx.stroke();
  }

  _drawEdgeHandle(ctx, [x, y], angle, len, active, accent) {
    const w = Math.max(10, Math.min(24, len * 0.4)), h = active ? 9 : 7;
    ctx.save();
    ctx.translate(x, y); ctx.rotate(angle);
    ctx.beginPath(); ctx.roundRect(-w / 2, -h / 2, w, h, h / 2);
    ctx.fillStyle = active ? "#fff" : accent; ctx.fill();
    ctx.strokeStyle = active ? accent : "#fff"; ctx.lineWidth = 2; ctx.stroke();
    ctx.restore();
  }

  _drawRotateHandle(ctx, anchor, [x, y], active, accent) {
    ctx.beginPath(); ctx.moveTo(...anchor); ctx.lineTo(x, y);
    ctx.strokeStyle = "rgba(0,0,0,0.6)"; ctx.lineWidth = 4; ctx.stroke();
    ctx.strokeStyle = "rgba(255,255,255,0.85)"; ctx.lineWidth = 1.8; ctx.stroke();
    const r = active ? 13 : 11, color = active ? accent : "#fff";
    ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2);
    ctx.fillStyle = active ? "#fff" : accent; ctx.fill();
    ctx.strokeStyle = color; ctx.lineWidth = 2.5; ctx.stroke();
    const end = -Math.PI * 0.25, ir = 5.2;
    ctx.beginPath(); ctx.arc(x, y, ir, Math.PI * 0.25, end + Math.PI * 2);
    ctx.strokeStyle = color; ctx.lineWidth = 1.8; ctx.lineCap = "round"; ctx.stroke();
    const ax = x + Math.cos(end) * ir, ay = y + Math.sin(end) * ir, back = end - Math.PI / 2;
    ctx.beginPath();
    ctx.moveTo(ax + Math.cos(back - 0.55) * 3.8, ay + Math.sin(back - 0.55) * 3.8);
    ctx.lineTo(ax, ay);
    ctx.lineTo(ax + Math.cos(back + 0.55) * 3.8, ay + Math.sin(back + 0.55) * 3.8);
    ctx.stroke();
    ctx.lineCap = "butt";
  }

  _drawFrame(ctx, points) {
    ctx.beginPath(); points.forEach(([x, y], i) => i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)); ctx.closePath();
  }

  /** The crop box on the screen: top left, top right, bottom right, bottom left. */
  _cropBox(t) {
    const { x, y, w, h } = this._st.crop;
    return [[x, y], [x + w, y], [x + w, y + h], [x, y + h]].map(([px, py]) => t.o2s([px * t.fw, py * t.fh]));
  }

  _fitStage(canvas) {
    const im = this._img(), wrap = canvas.parentElement;
    if (!im || !wrap || !wrap.clientWidth) return;
    const { fw, fh } = this._orientSize(im), st = this._st;
    const ratio = canvas === this._s2 && this._cropped() ? (st.crop.w * fw) / (st.crop.h * fh) : fw / fh;
    const px = `${Math.max(200, Math.round(wrap.clientWidth / ratio))}px`;
    if (wrap.style.height !== px) wrap.style.height = px;
  }

  _draw1() {
    this._fitStage(this._s1);
    const st = this._st, t = this._view(this._s1), ctx = this._s1Ctx;
    if (!t || !this._fitCanvas(this._s1, ctx)) return;
    this._drawBase(ctx, t);
    if (st.grid) {
      const step = Math.max(36, Math.round(t.cw / 12));
      ctx.strokeStyle = "rgba(255,255,255,0.4)"; ctx.lineWidth = 1; ctx.beginPath();
      for (let x = (t.cw / 2) % step; x < t.cw; x += step) { ctx.moveTo(x, 0); ctx.lineTo(x, t.ch); }
      for (let y = (t.ch / 2) % step; y < t.ch; y += step) { ctx.moveTo(0, y); ctx.lineTo(t.cw, y); }
      ctx.stroke();
    }
    if (this._cropped()) {
      const box = this._cropBox(t), accent = this._accent();
      this._drawFrame(ctx, box); ctx.rect(0, 0, t.cw, t.ch);
      ctx.fillStyle = "rgba(10,14,20,0.6)"; ctx.fill("evenodd");
      this._drawFrame(ctx, box); ctx.strokeStyle = "#fff"; ctx.lineWidth = 2; ctx.stroke();
      box.forEach((corner, i) => this._drawHandle(ctx, corner, this._d1?.corner === i, accent));
    }
  }

  /** Where the corner handles are on the screen: a little outside the row of digits. */
  _handles(t) {
    const q = this._st.corners.map((corner) => t.b2s(corner));
    return q.map(([x, y], i) => {
      const a = q[(i + 1) % 4], b = q[(i + 3) % 4], da = distance(q[i], a) || 1, db = distance(q[i], b) || 1;
      return [
        between(x + HANDLE * ((x - a[0]) / da + (x - b[0]) / db), 10, t.cw - 10),
        between(y + HANDLE * ((y - a[1]) / da + (y - b[1]) / db), 10, t.ch - 10),
      ];
    });
  }

  /** Side handles and rotate knob around the frame for default rectangle editing. */
  _boxControls(t) {
    const frame = this._handles(t);
    const edges = [0, 1, 2, 3].map((i) => {
      const a = frame[i], b = frame[(i + 1) % 4];
      return { pt: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], angle: Math.atan2(b[1] - a[1], b[0] - a[0]), len: distance(a, b) };
    });
    const top = edges[0].pt, bot = edges[2].pt, dy = distance(top, bot) || 1;
    const up = [(top[0] - bot[0]) / dy, (top[1] - bot[1]) / dy];
    const place = (side) => {
      const anchor = side > 0 ? top : bot;
      return { side, anchor, pt: [anchor[0] + side * ROTATE_STEM * up[0], anchor[1] + side * ROTATE_STEM * up[1]] };
    };
    const fits = ([x, y]) => x >= 16 && x <= t.cw - 16 && y >= 16 && y <= t.ch - 16;
    const locked = this._d2?.mode === "rotate" ? this._d2.rotateSide : null;
    let rot = place(locked ?? 1);
    if (locked === null && !fits(rot.pt) && fits(place(-1).pt)) rot = place(-1);
    rot.pt = [between(rot.pt[0], 14, t.cw - 14), between(rot.pt[1], 14, t.ch - 14)];
    return { frame, edges, rot };
  }

  _draw2() {
    this._fitStage(this._s2);
    const st = this._st, t = this._view(this._s2, st.zoom), ctx = this._s2Ctx;
    if (!t || !this._fitCanvas(this._s2, ctx)) return;
    const accent = this._accent();
    this._drawBase(ctx, t);

    if (st.p1) {
      const at = t.b2s(st.p1);
      if (this._hover) {
        ctx.setLineDash([5, 5]); ctx.strokeStyle = accent; ctx.lineWidth = 2;
        ctx.beginPath(); ctx.moveTo(...at); ctx.lineTo(...t.b2s(this._hover)); ctx.stroke(); ctx.setLineDash([]);
      }
      this._drawHandle(ctx, at, this._d2?.mode === "first" && this._d2.moved, accent);
    }
    if (!st.corners) return;

    const r = rectLayout(st.corners, st.digits), H = solveH(r.dstQuad, st.corners);
    for (let i = 0; H && i < st.digits; i++) {
      const x0 = r.padX + i * r.pitch, x1 = x0 + r.digitW, y0 = r.padY, y1 = r.padY + r.regH;
      this._drawFrame(ctx, [[x0, y0], [x1, y0], [x1, y1], [x0, y1]].map(([x, y]) => t.b2s(applyH(H, x, y))));
      ctx.strokeStyle = "rgba(0,0,0,0.8)"; ctx.lineWidth = 3.5; ctx.stroke();
      ctx.strokeStyle = this._digitColor(i); ctx.lineWidth = 1.8; ctx.stroke();
    }
    if (st.freeCorners) {
      const handles = this._handles(t);
      this._drawFrame(ctx, handles); ctx.strokeStyle = "rgba(255,255,255,0.75)"; ctx.lineWidth = 1.5; ctx.stroke();
      handles.forEach((handle, i) => this._drawHandle(ctx, handle, this._d2?.corner === i, accent));
    } else {
      const { frame, edges, rot } = this._boxControls(t);
      this._drawFrame(ctx, frame); ctx.strokeStyle = "rgba(255,255,255,0.75)"; ctx.lineWidth = 1.5; ctx.stroke();
      this._drawRotateHandle(ctx, rot.anchor, rot.pt, this._d2?.mode === "rotate", accent);
      edges.forEach((edge, i) => this._drawEdgeHandle(ctx, edge.pt, edge.angle, edge.len, this._d2?.mode === "edge" && this._d2.edge === i, accent));
    }
  }

  _drawPreview() {
    const st = this._st, corners = st.corners, im = this._img();
    if (!corners || !im || st.step !== 2) return;
    const r = rectLayout(corners, st.digits), H = solveH(r.dstQuad, corners);
    if (!H) { this._rectCtx.clearRect(0, 0, this._rect.width, this._rect.height); return; }
    const { outW, outH } = r, off = document.createElement("canvas"); off.width = outW; off.height = outH;
    const octx = off.getContext("2d"), out = octx.createImageData(outW, outH);
    const dst = out.data, src = im.pixels, sw = im.width, sh = im.height, [a, b, c, d, e, f, g, h] = H;
    for (let y = 0; y < outH; y++) {
      const by = b * y + c, ey = e * y + f, hy = h * y + 1;
      for (let x = 0; x < outW; x++) {
        const w = g * x + hy, sx = (a * x + by) / w, sy = (d * x + ey) / w, idx = (y * outW + x) * 4;
        if (sx >= 0 && sx < sw - 1 && sy >= 0 && sy < sh - 1) {
          const x0 = sx | 0, y0 = sy | 0, fx = sx - x0, fy = sy - y0;
          const w00 = (1 - fx) * (1 - fy), w10 = fx * (1 - fy), w01 = (1 - fx) * fy, w11 = fx * fy;
          const i00 = (y0 * sw + x0) * 4, i10 = i00 + 4, i01 = i00 + sw * 4, i11 = i01 + 4;
          dst[idx] = src[i00] * w00 + src[i10] * w10 + src[i01] * w01 + src[i11] * w11;
          dst[idx + 1] = src[i00 + 1] * w00 + src[i10 + 1] * w10 + src[i01 + 1] * w01 + src[i11 + 1] * w11;
          dst[idx + 2] = src[i00 + 2] * w00 + src[i10 + 2] * w10 + src[i01 + 2] * w01 + src[i11 + 2] * w11;
          dst[idx + 3] = 255;
        } else { dst[idx] = 14; dst[idx + 1] = 19; dst[idx + 2] = 24; dst[idx + 3] = 255; }
      }
    }
    octx.putImageData(out, 0, 0);

    // Only the row itself and the digits read above it, as large as they fit
    const top = r.padY - 0.62 * r.regH, high = 1.86 * r.regH, wide = this._rect.clientWidth, tall = this._rect.clientHeight;
    if (!this._fitCanvas(this._rect, this._rectCtx)) return;
    const ctx = this._rectCtx, scale = Math.min(wide / outW, tall / high), left = (wide - outW * scale) / 2, up = (tall - high * scale) / 2;
    ctx.fillStyle = "#0e1318"; ctx.fillRect(0, 0, wide, tall);
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(off, 0, top, outW, high, left, up, outW * scale, high * scale);

    const rd = st.reading, y = up + (r.padY - top) * scale, boxW = r.digitW * scale, boxH = r.regH * scale;
    ctx.font = `700 ${Math.max(14, Math.round(boxH * 0.45))}px sans-serif`; ctx.textAlign = "center"; ctx.textBaseline = "bottom";
    for (let i = 0; i < st.digits; i++) {
      const x = left + (r.padX + i * r.pitch) * scale, color = this._digitColor(i);
      ctx.strokeStyle = "rgba(0,0,0,0.9)"; ctx.lineWidth = 4; ctx.strokeRect(x, y, boxW, boxH);
      if (rd) ctx.strokeText(rd.digits[i], x + boxW / 2, y - 3);
      ctx.strokeStyle = color; ctx.lineWidth = 2; ctx.strokeRect(x, y, boxW, boxH);
      ctx.fillStyle = color;
      if (rd) ctx.fillText(rd.digits[i], x + boxW / 2, y - 3);
      if (st.decimals && i === st.digits - st.decimals) {
        ctx.fillStyle = "#fff"; ctx.beginPath(); ctx.arc(x - ((r.pitch - r.digitW) * scale) / 2, y + boxH + 5, 3.2, 0, Math.PI * 2); ctx.fill();
      }
    }
  }

  // ---- Server calls ----
  _invalidate() {
    clearTimeout(this._recTimer);
    const st = this._st;
    st.ver++;
    st.reading = st.banner = null;
    st.detecting = false;
  }

  _queueRead(delay = 0, warning = null) {
    this._invalidate();
    if (warning) this._st.banner = { kind: "warn", text: warning };
    if (this._st.corners) this._recTimer = setTimeout(() => this._read(), delay);
    this._syncUI(); this._redraw();
  }

  async _read() {
    const st = this._st, corners = st.corners, ver = st.ver;
    if (!corners) return;
    try {
      const data = await this._api("recognize", { wide_angle: st.wideAngle, corners, digits: st.digits, decimals: st.decimals });
      if (st.ver !== ver) return;
      if (Number.isFinite(data?.value)) st.reading = data;
      else {
        st.reading = null;
        st.banner = { kind: "error", text: "Some digits are unclear. Adjust the boxes." };
      }
    } catch (err) {
      if (st.ver !== ver) return;
      st.reading = null;
      if (err?.status_code === 404) { this._err(err); return; }
      st.banner = { kind: "error", text: err?.body?.message || err?.message || "Could not read the numbers. Try adjusting the boxes." };
    }
    this._syncUI(); this._redraw();
  }

  /** Look for the row ("detect"), or move tapped boxes exactly onto the digits ("snap"). */
  async _find(action) {
    const st = this._st;
    this._invalidate();
    const ver = st.ver, looking = st.detecting = action === "detect";
    this._syncUI(); this._redraw();
    let missed = false;
    try {
      const where = looking
        ? { rot90: st.rot90, fine_deg: st.fineDeg, crop: [st.crop.x, st.crop.y, st.crop.w, st.crop.h] }
        : { corners: st.corners };
      const data = await this._api(action, { wide_angle: st.wideAngle, digits: st.digits, ...where });
      if (st.ver !== ver) return;
      if (data.found || data.snapped) st.corners = data.corners;
      else missed = looking;
      if (data.found) st.p1 = st.ends = null;
    } catch (err) {
      if (st.ver !== ver) return;
      if (err?.status_code === 404) { this._err(err); return; }
      missed = looking;
    }
    this._queueRead(0, missed && "Could not find the digits. Tap them instead.");
  }

  _canSave() {
    const st = this._st, rd = st.reading;
    return st.step === 2 && !st.saving && !st.saved && Number.isFinite(rd?.value) && rd.min_confidence >= rd.readable_threshold;
  }

  async _save() {
    const st = this._st, corners = st.corners;
    if (!corners || !this._canSave()) return;
    st.saving = true; st.banner = null; this._syncUI();
    try {
      await this._api("save", {
        wide_angle: st.wideAngle, rot90: st.rot90, fine_deg: st.fineDeg,
        crop: [st.crop.x, st.crop.y, st.crop.w, st.crop.h],
        corners, digits: st.digits, decimals: st.decimals,
      });
      st.saving = false; st.saved = true;
      this._syncUI();
      // The dialog adds the meter, unless its tab was closed or is asleep. Then do it here.
      setTimeout(async () => {
        try {
          const { type, reason } = await this._hass.callApi("POST", `config/config_entries/flow/${this._flow}`, {});
          if (type !== "create_entry" && reason !== "reconfigure_successful") throw new Error();
        } catch (err) {
          if (err?.status_code !== 404) { this._leave("Could not finish setup."); return; }
          window.close();
        }
        location.href = METERS_URL;
      }, 1200);
    } catch (err) {
      st.saving = false;
      if (err?.status_code === 404) { this._err(err); return; }
      st.banner = { kind: "error", text: err?.body?.message || err?.message || "Could not save." };
      this._syncUI();
    }
  }

  // ---- UI state ----
  _syncUI() {
    const st = this._st, $ = this.$, rd = st.reading, two = st.step === 2;
    const show = (id, visible) => $(id).classList.toggle("hidden", !visible);
    $("nav1").className = two ? "done" : "active";
    $("nav2").className = two ? "active" : "";
    show("step1", !two); show("step2", two);
    $("step2").inert = st.saving || st.saved;

    $("lensCorrection").value = st.wideAngle ? "wide_angle_120" : "none";
    const deg = (Math.round((180 - ((540 - st.rot90 - st.fineDeg) % 360)) * 10) / 10) || 0;
    $("valAngle").textContent = `${Number.isInteger(deg) ? deg : deg.toFixed(1)}°`.replace("-", "−");
    $("rangeFine").value = String(st.fineDeg);
    show("btnReset", st.rot90 || st.fineDeg || this._cropped());

    show("btnClear", (st.p1 || st.corners) && !st.saved);
    show("btnCorners", st.corners && !st.saved);
    $("btnCorners").classList.toggle("active", st.freeCorners);
    $("btnCorners").setAttribute("aria-pressed", String(st.freeCorners));
    show("notMarked", !st.corners); show("rectCanvas", st.corners); show("numbers", st.corners);
    $("note").textContent = st.banner?.kind === "warn" ? st.banner.text : "";
    $("btnDetect").disabled = st.detecting;
    $("btnDetect").textContent = st.detecting ? "Looking…" : "Find automatically";
    $("btnSave").disabled = !this._canSave();
    $("btnSave").textContent = st.saved ? "Saved" : st.saving ? "Saving…" : "Save";
    $("valDig").textContent = st.digits;
    $("valDec").textContent = st.decimals;
    $("btnDigDec").disabled = st.digits <= 4;
    $("btnDigInc").disabled = st.digits >= 12;
    $("btnDecDec").disabled = st.decimals <= 0;
    $("btnDecInc").disabled = st.decimals >= Math.min(6, st.digits - 1);

    const error = st.banner?.kind === "error" && st.banner.text, clear = rd && rd.min_confidence >= rd.readable_threshold;
    $("say").innerHTML = st.saved ? "Saved. Going back to Home Assistant…"
      : !st.corners ? (st.p1 ? "Now tap the <strong>last digit</strong>." : "Tap the <strong>first digit</strong>.")
      : !rd && !error ? "One moment…"
      : clear ? "Same number as on your meter? Then tap <strong>Save</strong>."
      : st.freeCorners ? "Drag the corners so that each box holds one digit."
      : "Move, stretch the sides, or rotate so each digit fits.";
    $("readingNum").textContent = rd?.text ?? "…";
    $("readingUnit").textContent = rd ? st.unit : "";
    $("readingStatus").className = `status ${error || (rd && !clear) ? "bad" : clear ? "good" : ""}`;
    $("readingStatus").textContent = error || (!rd ? "Reading…" : !clear ? "Some digits are unclear." : rd.turning ? "✓ Clear, the last wheel is turning" : "✓ Clear");
  }

  _setZoom(z) {
    const v = this._st.zoom;
    v.z = between(z, 1, 6);
    if (v.z <= 1.01) { v.z = 1; v.x = v.y = 0; }
    this._draw2();
  }

  _wireControls() {
    const $ = this.$, st = this._st;
    const go = (step) => {
      if (!this._img() || $("btnNext").disabled || st.saving || st.saved) return;
      st.step = step;
      if (step === 2) { this._setZoom(1); this._queueRead(); }
      else { this._invalidate(); this._syncUI(); this._draw1(); }
    };
    $("btnNext").onclick = () => go(2);
    $("btnBack").onclick = () => go(1);

    $("lensCorrection").onchange = (event) => this._showPhoto(event.target.value === "wide_angle_120");
    $("btnRetake").onclick = () => this._showPhoto(st.wideAngle, true);

    const rot90 = (degrees) => {
      st.rot90 = (st.rot90 + degrees) % 360;
      for (let turns = degrees; turns > 0; turns -= 90) {
        const { x, y, w, h } = st.crop;
        st.crop = { x: Math.max(0, 1 - y - h), y: x, w: h, h: w };
      }
      this._syncUI(); this._draw1();
    };
    $("btnRot90").onclick = () => rot90(90);
    const fine = (degrees) => {
      st.fineDeg = between(Math.round(degrees * 10) / 10, -45, 45) || 0;
      st.grid = true;
      clearTimeout(this._gridTimer);
      this._gridTimer = setTimeout(() => { st.grid = false; this._draw1(); }, 4000);
      this._syncUI(); this._draw1();
    };
    $("rangeFine").oninput = (event) => fine(Number(event.target.value));
    $("btnFineL").onclick = () => fine(st.fineDeg - 0.1);
    $("btnFineR").onclick = () => fine(st.fineDeg + 0.1);
    $("btnReset").onclick = () => {
      st.rot90 = st.fineDeg = 0; st.crop = { x: 0, y: 0, w: 1, h: 1 };
      this._syncUI(); this._draw1();
    };

    $("btnDetect").onclick = () => this._find("detect");
    $("btnClear").onclick = () => { st.p1 = st.ends = st.corners = null; st.freeCorners = false; this._setZoom(1); this._queueRead(); };
    $("btnCorners").onclick = () => { st.freeCorners = !st.freeCorners; this._syncUI(); this._draw2(); };
    const count = (digits, decimals) => {
      st.digits = between(st.digits + digits, 4, 12);
      st.decimals = between(st.decimals + decimals, 0, Math.min(6, st.digits - 1));
      if (digits && st.ends) { st.corners = cornersFromEnds(...st.ends, st.digits); this._find("snap"); }
      else this._queueRead();
    };
    $("btnDigDec").onclick = () => count(-1, 0); $("btnDigInc").onclick = () => count(1, 0);
    $("btnDecDec").onclick = () => count(0, -1); $("btnDecInc").onclick = () => count(0, 1);
    $("btnSave").onclick = () => this._save();
  }

  async _showPhoto(wideAngle, retake = false) {
    const st = this._st, btn = this.$("btnRetake");
    const controls = [btn, this.$("lensCorrection"), this.$("btnNext")];
    for (const control of controls) control.disabled = true;
    if (retake) btn.textContent = "Taking photo…";

    this._invalidate();
    try {
      if (retake || !this._imgs.has(wideAngle)) {
        const old = this._img();
        const { photo } = await this._api(retake ? "retake" : "image", { wide_angle: wideAngle });
        await this._loadImg(wideAngle, photo);
        if (retake) {
          this._imgs.delete(!wideAngle);
          if (old.width !== this._img().width || old.height !== this._img().height) {
            st.p1 = st.ends = st.corners = null; st.freeCorners = false;
          }
        }
      }
      if (wideAngle !== st.wideAngle) this._remapMarks(wideAngle);
      st.wideAngle = wideAngle;
      this.$("globalBanner").classList.add("hidden");
      this._syncUI();
      this._draw1();
    } catch (err) {
      this._syncUI();
      this._err(err);
    } finally {
      for (const control of controls) control.disabled = false;
      btn.textContent = "New photo";
    }
  }

  _pt(c, e) { const r = c.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; }

  _clamp([x, y]) { const i = this._img(); return i ? [between(x, 4, i.width - 4), between(y, 4, i.height - 4)] : [x, y]; }

  _wireStage1() {
    const c = this._s1, st = this._st;
    const grab = (e) => {
      const pt = this._pt(c, e), t = this._view(c), box = this._cropped() && this._cropBox(t), reach = e.pointerType === "touch" ? 28 : 14;
      if (!box) return { mode: "draw" };
      const near = box.map((corner) => distance(pt, corner)), corner = near.indexOf(Math.min(...near));
      if (near[corner] <= reach) return { mode: "corner", corner };
      return { mode: inPoly(pt, box) ? "move" : "draw" };
    };
    c.onpointerdown = (e) => {
      if (!e.isPrimary || !this._img()) return;
      c.setPointerCapture(e.pointerId);
      const { x, y, w, h } = st.crop;
      this._d1 = { ...grab(e), at: this._pt(c, e), crop: { l: x, t: y, r: x + w, b: y + h } };
    };
    c.onpointermove = (e) => {
      if (!e.isPrimary || !this._img()) return;
      const d = this._d1, pt = this._pt(c, e), t = this._view(c), least = 0.08;
      if (!d) { const { mode, corner } = grab(e); c.style.cursor = mode === "corner" ? (corner % 2 ? "nesw-resize" : "nwse-resize") : mode === "move" ? "move" : "crosshair"; return; }
      if (!d.moved && distance(pt, d.at) < 6) return;
      d.moved = true;
      const part = (p) => { const [x, y] = t.s2o(p); return [between(x / t.fw, 0, 1), between(y / t.fh, 0, 1)]; };
      const [x, y] = part(pt), [x0, y0] = part(d.at);
      let { l, t: top, r, b } = d.crop;
      if (d.mode === "draw") {
        l = Math.min(x0, x, 1 - least); r = Math.max(x0, x, l + least); top = Math.min(y0, y, 1 - least); b = Math.max(y0, y, top + least);
      } else if (d.mode === "move") {
        const dx = between(x - x0, -l, 1 - r), dy = between(y - y0, -top, 1 - b);
        l += dx; r += dx; top += dy; b += dy;
      } else {
        if (d.corner === 0 || d.corner === 3) l = Math.min(x, r - least); else r = Math.max(x, l + least);
        if (d.corner < 2) top = Math.min(y, b - least); else b = Math.max(y, top + least);
      }
      st.crop = { x: l, y: top, w: r - l, h: b - top };
      this._syncUI(); this._draw1();
    };
    c.onpointerup = c.onpointercancel = () => { this._d1 = null; this._draw1(); };
  }

  _wireStage2() {
    const c = this._s2, st = this._st, v = st.zoom;
    const grab = (e) => {
      const pt = this._pt(c, e), t = this._view(c, v), reach = e.pointerType === "touch" ? 28 : 14;
      if (st.p1) return { mode: distance(pt, t.b2s(st.p1)) <= reach ? "first" : "pan" };
      if (!st.corners) return { mode: "pan" };
      if (st.freeCorners) {
        const handles = this._handles(t), near = handles.map((handle) => distance(pt, handle)), corner = near.indexOf(Math.min(...near));
        if (near[corner] <= reach) return { mode: "corner", corner };
        return { mode: inPoly(pt, handles) ? "row" : "pan" };
      }
      const { frame, edges, rot } = this._boxControls(t);
      const targets = [
        ...edges.map((edge, i) => ({ mode: "edge", edge: i, angle: edge.angle, d: distance(pt, edge.pt) })),
        { mode: "rotate", rotateSide: rot.side, d: distance(pt, rot.pt) },
      ];
      const best = targets.reduce((a, b) => a.d < b.d ? a : b);
      const inside = inPoly(pt, frame);
      const limit = best.mode === "rotate" ? reach + 4 : inside ? Math.min(reach + 2, Math.min(edges[0].len, edges[1].len) / 4) : reach + 2;
      if (best.d <= limit) return best;
      return { mode: inside ? "row" : "pan" };
    };
    const two = () => {
      const [a, b] = this._ptrs.values();
      return { apart: Math.max(10, distance(a, b)), x: (a[0] + b[0]) / 2, y: (a[1] + b[1]) / 2 };
    };
    c.onpointerdown = (e) => {
      if (!this._img()) return;
      c.setPointerCapture(e.pointerId);
      const at = this._pt(c, e);
      this._ptrs.set(e.pointerId, at);
      if (this._ptrs.size === 2) { this._d2 = null; this._pinch = { ...two(), zoom: { ...v } }; return; }
      this._d2 = { ...grab(e), at, from: this._view(c, v).s2b(at), p1: st.p1, corners: st.corners, axes: st.corners ? quadAxes(st.corners) : null, zoom: { ...v }, touch: e.pointerType === "touch" };
    };
    c.onpointermove = (e) => {
      if (!this._img()) return;
      const pt = this._pt(c, e), d = this._d2;
      if (this._ptrs.has(e.pointerId)) this._ptrs.set(e.pointerId, pt);
      if (this._pinch) {
        const now = two(), { apart, x, y, zoom } = this._pinch;
        v.x = zoom.x + now.x - x; v.y = zoom.y + now.y - y;
        this._setZoom((zoom.z * now.apart) / apart);
        return;
      }
      if (!d) {
        const g = grab(e);
        c.style.cursor = g.mode === "edge"
          ? ["ns-resize", "nesw-resize", "ew-resize", "nwse-resize"][Math.round((g.angle * 4) / Math.PI + 8) % 4]
          : { corner: "grab", rotate: "grab", row: "move", first: "grab" }[g.mode] || (st.corners ? "default" : "crosshair");
        this._hover = st.p1 && e.pointerType === "mouse" ? this._view(c, v).s2b(pt) : null;
        if (st.p1) this._draw2();
        return;
      }
      if (!d.moved && distance(pt, d.at) < (d.touch ? 9 : 5)) return;
      d.moved = true;
      if (d.mode === "pan") { if (v.z > 1) { v.x = d.zoom.x + pt[0] - d.at[0]; v.y = d.zoom.y + pt[1] - d.at[1]; this._draw2(); } return; }
      const [x, y] = this._view(c, v).s2b(pt), im = this._img();
      if (d.mode === "first") { st.p1 = this._clamp([d.p1[0] + x - d.from[0], d.p1[1] + y - d.from[1]]); this._draw2(); return; }
      st.ends = null;
      if (d.mode === "corner") {
        const moved = this._clamp([d.corners[d.corner][0] + x - d.from[0], d.corners[d.corner][1] + y - d.from[1]]);
        st.corners = d.corners.map((corner, i) => i === d.corner ? moved : corner);
      } else if (d.mode === "row") {
        let dx = x - d.from[0], dy = y - d.from[1];
        const xs = d.corners.map((p) => p[0]), ys = d.corners.map((p) => p[1]);
        const loX = 4 - Math.min(...xs), hiX = im.width - 4 - Math.max(...xs);
        const loY = 4 - Math.min(...ys), hiY = im.height - 4 - Math.max(...ys);
        if (loX <= hiX) dx = between(dx, Math.min(0, loX), Math.max(0, hiX));
        if (loY <= hiY) dy = between(dy, Math.min(0, loY), Math.max(0, hiY));
        st.corners = d.corners.map(([px, py]) => [px + dx, py + dy]);
      } else if (d.mode === "edge") {
        const { u, v: vv, w, h } = d.axes, idx = [[0, 1], [1, 2], [2, 3], [3, 0]][d.edge];
        const dir = d.edge % 2 === 1 ? u : vv;
        const [a, b] = idx.map((i) => d.corners[i]);
        const m = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
        const [cx, cy] = this._clamp([m[0] + x - d.from[0], m[1] + y - d.from[1]]);
        const lo = d.edge === 1 ? 24 - w : d.edge === 2 ? 12 - h : -Infinity;
        const hi = d.edge === 3 ? w - 24 : d.edge === 0 ? h - 12 : Infinity;
        const delta = between((cx - m[0]) * dir[0] + (cy - m[1]) * dir[1], lo, hi);
        st.corners = d.corners.map(([px, py], i) => idx.includes(i) ? [px + delta * dir[0], py + delta * dir[1]] : [px, py]);
      } else if (d.mode === "rotate") {
        const [cx, cy] = d.axes.center;
        if (distance([x, y], d.axes.center) < 6) return;
        const a = Math.atan2(y - cy, x - cx) - Math.atan2(d.from[1] - cy, d.from[0] - cx), cos = Math.cos(a), sin = Math.sin(a);
        st.corners = d.corners.map(([px, py]) => [
          cx + (px - cx) * cos - (py - cy) * sin,
          cy + (px - cx) * sin + (py - cy) * cos,
        ]);
      }
      this._queueRead(160);
    };
    const tap = (at) => {
      const point = this._clamp(this._view(c, v).s2b(at));
      if (st.corners) return;
      if (!st.p1) { st.p1 = point; this._queueRead(); return; }
      const corners = cornersFromEnds(st.p1, point, st.digits);
      if (!corners || distance(this._view(c, v).b2s(st.p1), at) < 14) return;
      st.ends = [st.p1, point]; st.p1 = this._hover = null;
      st.corners = corners;
      this._find("snap");
    };
    c.onpointerup = (e) => {
      const d = this._d2;
      this._ptrs.delete(e.pointerId); this._pinch = this._d2 = null;
      if (d && !d.moved) tap(d.at); else this._draw2();
    };
    c.onpointercancel = (e) => { this._ptrs.delete(e.pointerId); this._pinch = this._d2 = null; this._draw2(); };
    c.onpointerleave = () => { this._hover = null; if (st.p1) this._draw2(); };
    c.addEventListener("wheel", (e) => {
      e.preventDefault();
      if (e.deltaY === 0) return;
      this._setZoom(v.z * (e.deltaY < 0 ? 1.15 : 1 / 1.15));
    }, { passive: false });
  }
}

if (!customElements.get("automatic-meter-reader-panel")) {
  customElements.define("automatic-meter-reader-panel", MeterReaderPanel);
}
