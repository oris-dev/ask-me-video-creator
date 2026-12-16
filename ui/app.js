"use strict";

// All visible text comes from strings.he.json. Never put Hebrew in this file.

const W = 1080;
const H = 1920;
const FIELDS = ["question", "acknowledge", "idea", "invitation"];

const state = {
  strings: {},
  theme: {},
  styles: [],
  style: "tip",
  backgrounds: [],
  background: null,
  poses: [],
  script: null,
  note: "",
  screen: "ask",
};

const imageCache = new Map();
let drawToken = 0;
let toastTimer = null;
let saveTimer = null;
let busy = false;

const $ = (sel) => document.querySelector(sel);
const t = (key) => state.strings[key] ?? key;

window.addEventListener("pywebviewready", start);

async function start() {
  try {
    const data = await window.pywebview.api.get_startup();
    state.strings = data.strings;
    state.theme = data.theme;
    state.styles = data.styles;
    state.backgrounds = data.backgrounds;
    state.background = data.backgrounds.includes("bg_room") ? "bg_room" : data.backgrounds[0];
    state.poses = data.poses;
    applyTheme();
    applyStrings();
    buildStyleButtons();
    buildBackgroundButtons();
    bindEvents();
    await restoreDraft();
  } catch (err) {
    console.error(err);
    showToast(t("load_error"));
  }
}

// --- setup ---------------------------------------------------------------

function applyTheme() {
  const root = document.documentElement.style;
  for (const key of ["bg", "bg2", "text", "neutral", "accent", "support"]) {
    if (state.theme[key]) root.setProperty(`--${key}`, state.theme[key]);
  }
}

function applyStrings() {
  document.title = t("app_title");
  document.querySelectorAll("[data-i18n]").forEach((el) => {
    el.textContent = t(el.dataset.i18n);
  });
  document.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
    el.placeholder = t(el.dataset.i18nPlaceholder);
  });
}

function buildStyleButtons() {
  const box = $("#styles");
  for (const style of state.styles) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "chip";
    btn.textContent = t(`style_${style}`);
    btn.dataset.style = style;
    btn.setAttribute("aria-pressed", String(style === state.style));
    btn.addEventListener("click", () => {
      state.style = style;
      box.querySelectorAll(".chip").forEach((b) =>
        b.setAttribute("aria-pressed", String(b.dataset.style === style)));
      scheduleSave();
    });
    box.appendChild(btn);
  }
}

async function buildBackgroundButtons() {
  const box = $("#backgrounds");
  for (const name of state.backgrounds) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "bg-option";
    btn.dataset.bg = name;
    btn.setAttribute("aria-pressed", String(name === state.background));
    const img = document.createElement("img");
    img.alt = "";
    const label = document.createElement("span");
    label.textContent = t(name);
    btn.append(img, label);
    btn.addEventListener("click", () => {
      state.background = name;
      box.querySelectorAll(".bg-option").forEach((b) =>
        b.setAttribute("aria-pressed", String(b.dataset.bg === name)));
      drawPreview();
      scheduleSave();
    });
    box.appendChild(btn);
    loadImage(`backgrounds/${name}`).then((im) => { img.src = im.src; }).catch(console.error);
  }
}

function bindEvents() {
  $("#btn-write").addEventListener("click", writeScript);
  $("#btn-another").addEventListener("click", anotherVersion);
  $("#btn-next").addEventListener("click", () => {
    readScriptFields();
    showScreen("make");
    drawPreview();
  });
  $("#btn-back-ask").addEventListener("click", () => showScreen("ask"));
  $("#btn-back-script").addEventListener("click", () => showScreen("script"));
  $("#btn-create").addEventListener("click", () => showToast(t("coming_soon")));
  $("#btn-crisis-back").addEventListener("click", () => showScreen("ask"));
  document.querySelectorAll("input, textarea").forEach((el) =>
    el.addEventListener("input", scheduleSave));
}

// --- flow ----------------------------------------------------------------

function showScreen(name) {
  for (const id of ["ask", "script", "crisis", "make"]) {
    $(`#screen-${id}`).hidden = id !== name;
  }
  $("main").scrollTop = 0;
  state.screen = name;
  scheduleSave();
}

async function writeScript() {
  const question = $("#question").value.trim();
  const answer = $("#answer").value.trim();
  if (!question) {
    showToast(t("need_question"));
    $("#question").focus();
    return;
  }
  if (!answer) {
    showToast(t("need_answer"));
    $("#answer").focus();
    return;
  }
  const result = await askForScript(question, answer, null);
  if (result) showScreen(result.status === "crisis" ? "crisis" : "script");
}

async function anotherVersion() {
  readScriptFields();
  const question = $("#question").value.trim();
  const answer = $("#answer").value.trim();
  const result = await askForScript(question, answer, state.script);
  if (result && result.status === "crisis") showScreen("crisis");
}

// Python runs this in a worker thread; we only show a waiting state here.
async function askForScript(question, answer, previous) {
  if (busy) return null;
  setBusy(true);
  try {
    const result = await window.pywebview.api.write_script(question, answer, state.style, previous);
    if (result.status === "ok") showScript(result);
    return result;
  } catch (err) {
    console.error(err);
    showToast(t("load_error"));
    return null;
  } finally {
    setBusy(false);
  }
}

function setBusy(on) {
  busy = on;
  for (const id of ["#btn-write", "#btn-another"]) {
    const btn = $(id);
    btn.disabled = on;
    btn.textContent = on ? t("writing") : t(btn.dataset.i18n);
  }
}

function showScript(result) {
  state.script = { ...result.script };
  state.note = result.note || (result.source === "mock" ? "mock" : "ai");
  for (const f of FIELDS) $(`#f-${f}`).value = state.script[f] ?? "";
  showNote();
  scheduleSave();
}

function showNote() {
  const note = $("#script-note");
  note.textContent = t(`note_${state.note || "ai"}`);
  note.classList.toggle("warn", state.note === "checks");
}

function readScriptFields() {
  if (!state.script) state.script = { pose: "listen" };
  for (const f of FIELDS) state.script[f] = $(`#f-${f}`).value.trim();
}

// --- draft ---------------------------------------------------------------

function scheduleSave() {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(saveDraft, 600);
}

function saveDraft() {
  if (state.script && !$("#screen-script").hidden) readScriptFields();
  const draft = {
    question: $("#question").value,
    answer: $("#answer").value,
    style: state.style,
    script: state.script,
    note: state.note,
    background: state.background,
    screen: state.screen === "crisis" ? "ask" : state.screen,
  };
  window.pywebview.api.save_draft(draft).catch(console.error);
}

async function restoreDraft() {
  const draft = await window.pywebview.api.load_draft();
  if (!draft) return;
  $("#question").value = draft.question || "";
  $("#answer").value = draft.answer || "";
  if (state.styles.includes(draft.style)) {
    state.style = draft.style;
    $("#styles").querySelectorAll(".chip").forEach((b) =>
      b.setAttribute("aria-pressed", String(b.dataset.style === draft.style)));
  }
  if (state.backgrounds.includes(draft.background)) {
    state.background = draft.background;
    $("#backgrounds").querySelectorAll(".bg-option").forEach((b) =>
      b.setAttribute("aria-pressed", String(b.dataset.bg === draft.background)));
  }
  if (draft.script) {
    state.script = draft.script;
    state.note = draft.note;
    for (const f of FIELDS) $(`#f-${f}`).value = state.script[f] ?? "";
    showNote();
    if (draft.screen === "script" || draft.screen === "make") {
      showScreen(draft.screen);
      if (draft.screen === "make") drawPreview();
    }
  }
}

// --- images and canvas ---------------------------------------------------

function loadImage(name) {
  if (!imageCache.has(name)) {
    const promise = window.pywebview.api.get_image(name).then((url) =>
      new Promise((resolve, reject) => {
        const img = new Image();
        img.onload = () => resolve(img);
        img.onerror = reject;
        img.src = url;
      }));
    promise.catch(() => imageCache.delete(name));
    imageCache.set(name, promise);
  }
  return imageCache.get(name);
}

async function drawPreview() {
  const token = ++drawToken;
  const pose = state.poses.includes(state.script.pose) ? `poses/${state.script.pose}` : "character/plain_closed";
  try {
    const [bg, person] = await Promise.all([
      loadImage(`backgrounds/${state.background}`),
      loadImage(pose),
    ]);
    if (token !== drawToken) return; // a newer draw started
    const ctx = $("#preview").getContext("2d");
    ctx.clearRect(0, 0, W, H);
    ctx.drawImage(bg, 0, 0, W, H);
    ctx.drawImage(person, 0, 0, W, H);
    drawQuestion(ctx, state.script.question);
  } catch (err) {
    console.error(err);
    showToast(t("load_error"));
  }
}

function drawQuestion(ctx, text) {
  if (!text) return;
  const font = state.theme.title_font || "Rubik";
  ctx.font = `700 76px "${font}", "Segoe UI", Arial, sans-serif`;
  ctx.direction = "rtl";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";

  const lines = wrapLines(ctx, text, 860);
  const lineHeight = 100;
  const padding = 44;
  const boxH = lines.length * lineHeight + padding * 2;
  const boxW = 960;
  const x = (W - boxW) / 2;
  const y = 200;

  ctx.fillStyle = state.theme.bg || "#FBF4E9";
  ctx.strokeStyle = state.theme.accent || "#E4572E";
  ctx.lineWidth = 8;
  ctx.beginPath();
  ctx.roundRect(x, y, boxW, boxH, 48);
  ctx.fill();
  ctx.stroke();

  ctx.fillStyle = state.theme.text || "#2E2A27";
  lines.forEach((line, i) => {
    ctx.fillText(line, W / 2, y + padding + lineHeight * (i + 0.5));
  });
}

function wrapLines(ctx, text, maxWidth) {
  const words = text.split(/\s+/).filter(Boolean);
  const lines = [];
  let line = "";
  for (const word of words) {
    const test = line ? `${line} ${word}` : word;
    if (ctx.measureText(test).width > maxWidth && line) {
      lines.push(line);
      line = word;
    } else {
      line = test;
    }
  }
  if (line) lines.push(line);
  return lines;
}

// --- messages ------------------------------------------------------------

function showToast(message) {
  const el = $("#toast");
  el.textContent = message;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 3500);
}
