"use strict";

// All visible text comes from strings.he.json. Never put Hebrew in this file.

const W = 1080;
const H = 1920;
const FIELDS = ["question", "acknowledge", "idea", "invitation"];

const state = {
  strings: {},
  theme: {},
  versions: [],
  versionIndex: 0,
  styles: [],
  style: "tip",
  backgrounds: [],
  background: null,
  poses: [],
  script: null,
};

const imageCache = new Map();
let drawToken = 0;
let toastTimer = null;

const $ = (sel) => document.querySelector(sel);
const t = (key) => state.strings[key] ?? key;

window.addEventListener("pywebviewready", start);

async function start() {
  try {
    const data = await window.pywebview.api.get_startup();
    state.strings = data.strings;
    state.theme = data.theme;
    state.versions = data.sample_versions;
    state.styles = data.styles;
    state.backgrounds = data.backgrounds;
    state.background = data.backgrounds.includes("bg_room") ? "bg_room" : data.backgrounds[0];
    state.poses = data.poses;
    applyTheme();
    applyStrings();
    buildStyleButtons();
    buildBackgroundButtons();
    bindEvents();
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
}

// --- flow ----------------------------------------------------------------

function showScreen(name) {
  for (const id of ["ask", "script", "make"]) {
    $(`#screen-${id}`).hidden = id !== name;
  }
  $("main").scrollTop = 0;
}

function writeScript() {
  const question = $("#question").value.trim();
  if (!question) {
    showToast(t("need_question"));
    $("#question").focus();
    return;
  }
  // Step 1: sample script only. Step 2 replaces this with the real writer.
  state.versionIndex = 0;
  loadVersion(question);
  showScreen("script");
}

function anotherVersion() {
  const question = $("#f-question").value.trim();
  state.versionIndex = (state.versionIndex + 1) % state.versions.length;
  loadVersion(question);
}

function loadVersion(question) {
  const version = { ...state.versions[state.versionIndex] };
  if (question) version.question = question;
  state.script = version;
  for (const f of FIELDS) $(`#f-${f}`).value = version[f] ?? "";
}

function readScriptFields() {
  for (const f of FIELDS) state.script[f] = $(`#f-${f}`).value.trim();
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
