"use strict";

// All visible text comes from strings.he.json. Never put Hebrew in this file.

const W = 1080;
const H = 1920;
const POST_W = 1080;
const POST_H = 1350;
const HEAD_TOP = 0.297; // where her hair starts, as a share of the character image height
const FONTS = [["Rubik-Regular.ttf", "400"], ["Rubik-Bold.ttf", "700"]];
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
  view: "video",
  voiceReady: false,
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
    await loadFonts();
    applyTheme();
    applyStrings();
    buildStyleButtons();
    buildBackgroundButtons();
    bindEvents();
    await restoreDraft();
    setVoiceInfo(await window.pywebview.api.voice_info());
  } catch (err) {
    console.error(err);
    showToast(t("load_error"));
  }
}

// --- setup ---------------------------------------------------------------

// Fonts come from the app itself, never from the internet.
async function loadFonts() {
  const family = state.theme.title_font || "Rubik";
  await Promise.all(FONTS.map(async ([file, weight]) => {
    try {
      const url = await window.pywebview.api.get_font(file);
      const face = new FontFace(family, `url(${url})`, { weight });
      document.fonts.add(await face.load());
    } catch (err) {
      console.error("font", file, err);
    }
  }));
  await document.fonts.ready;
}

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
    showReadText();
    showScreen("record");
  });
  $("#btn-record").addEventListener("click", toggleRecording);
  $("#btn-voice-file").addEventListener("click", chooseVoiceFile);
  $("#btn-record-next").addEventListener("click", () => {
    showScreen("make");
    drawPreview();
  });
  $("#btn-back-script2").addEventListener("click", () => showScreen("script"));
  $("#btn-cancel").addEventListener("click", () => window.pywebview.api.cancel_video());
  $("#btn-save-video").addEventListener("click", saveVideo);
  $("#btn-back-make").addEventListener("click", () => {
    $("#video").pause();
    showScreen("make");
  });
  $("#btn-back-ask").addEventListener("click", () => showScreen("ask"));
  $("#btn-back-script").addEventListener("click", () => showScreen("script"));
  $("#btn-create").addEventListener("click", createVideo);
  $("#btn-save-image").addEventListener("click", saveImage);
  document.querySelectorAll("#views .chip").forEach((btn) =>
    btn.addEventListener("click", () => setView(btn.dataset.view)));
  $("#btn-crisis-back").addEventListener("click", () => showScreen("ask"));
  document.querySelectorAll("input, textarea").forEach((el) =>
    el.addEventListener("input", scheduleSave));
}

// --- flow ----------------------------------------------------------------

function showScreen(name) {
  for (const id of ["ask", "script", "record", "crisis", "make", "video"]) {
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

let waitTimer = null;

function showWaiting(on) {
  const el = $("#waiting");
  clearInterval(waitTimer);
  el.hidden = !on;
  if (!on) return;
  const started = Date.now();
  const tick = () => {
    const secs = Math.floor((Date.now() - started) / 1000);
    el.textContent = t("waiting").replace("{s}", String(secs));
  };
  tick();
  waitTimer = setInterval(tick, 1000);
}

function setBusy(on) {
  busy = on;
  showWaiting(on);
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

// --- voice ---------------------------------------------------------------

let recorder = null;
let recordTimer = null;
const MAX_RECORD_SECONDS = 120;

function showReadText() {
  const box = $("#read-text");
  box.replaceChildren();
  for (const f of FIELDS) {
    const text = state.script && state.script[f];
    if (!text) continue;
    const p = document.createElement("p");
    p.textContent = text;
    box.appendChild(p);
  }
}

async function toggleRecording() {
  if (recorder) {
    recorder.stop();
    return;
  }
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: false, noiseSuppression: true, autoGainControl: true },
    });
  } catch (err) {
    console.error(err);
    showToast(t("mic_error"));
    return;
  }
  const chunks = [];
  recorder = new MediaRecorder(stream, { mimeType: "audio/webm;codecs=opus" });
  recorder.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
  recorder.onstop = async () => {
    stream.getTracks().forEach((tr) => tr.stop());
    clearInterval(recordTimer);
    recorder = null;
    setRecordButton(false);
    setVoiceBusy(true);
    try {
      const url = await blobToDataURL(new Blob(chunks, { type: "audio/webm" }));
      handleVoiceResult(await window.pywebview.api.save_recording(url));
    } catch (err) {
      console.error(err);
      handleVoiceResult({ ok: false, error: "voice_error" });
    }
  };
  recorder.start(1000);
  const started = Date.now();
  setRecordButton(true, 0);
  recordTimer = setInterval(() => {
    const secs = Math.floor((Date.now() - started) / 1000);
    setRecordButton(true, secs);
    if (secs >= MAX_RECORD_SECONDS && recorder) recorder.stop();
  }, 500);
}

function setRecordButton(on, secs = 0) {
  const btn = $("#btn-record");
  btn.classList.toggle("recording", on);
  btn.textContent = on ? `${t("record_stop")}  ${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, "0")}` : t("record_start");
  $("#btn-voice-file").disabled = on;
}

function blobToDataURL(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = reject;
    reader.readAsDataURL(blob);
  });
}

async function chooseVoiceFile() {
  if (recorder) return;
  setVoiceBusy(true);
  try {
    const result = await window.pywebview.api.choose_voice_file(t("audio_files"));
    if (result) handleVoiceResult(result);
    else setVoiceBusy(false);
  } catch (err) {
    console.error(err);
    handleVoiceResult({ ok: false, error: "voice_error" });
  }
}

function setVoiceBusy(on) {
  $("#btn-record").disabled = on;
  $("#btn-voice-file").disabled = on;
  if (on) $("#voice-status").textContent = t("voice_processing");
  else setVoiceInfo({ ready: state.voiceReady, seconds: state.voiceSeconds });
}

async function handleVoiceResult(result) {
  $("#btn-record").disabled = false;
  $("#btn-voice-file").disabled = false;
  if (result && result.ok) {
    setVoiceInfo({ ready: true, seconds: result.seconds });
  } else {
    setVoiceInfo({ ready: state.voiceReady, seconds: state.voiceSeconds });
    showToast(t((result && result.error) || "voice_error"));
  }
}

async function setVoiceInfo(info) {
  state.voiceReady = !!info.ready;
  state.voiceSeconds = info.seconds;
  $("#voice-status").textContent = info.ready
    ? t("voice_ready").replace("{s}", String(Math.round(info.seconds)))
    : t("voice_none");
  const audio = $("#voice-audio");
  audio.hidden = !info.ready;
  if (info.ready) {
    try {
      audio.src = await window.pywebview.api.get_voice_url();
    } catch (err) {
      console.error(err);
    }
  }
}

// --- video ---------------------------------------------------------------

// One short phrase at a time, split where she naturally pauses: after
// punctuation. A clause longer than MAX_CAPTION_WORDS is cut into even parts.
const MAX_CAPTION_WORDS = 8;

function splitPhrases(text) {
  const words = (text || "").split(/\s+/).filter(Boolean);
  const clauses = [];
  let cur = [];
  for (const word of words) {
    cur.push(word);
    if (/[.?!,:;]$/.test(word)) {
      clauses.push(cur);
      cur = [];
    }
  }
  if (cur.length) clauses.push(cur);
  // Join a one-word clause to its neighbor, so no caption is a lone word.
  for (let i = clauses.length - 1; i > 0; i--) {
    if (clauses[i].length === 1 || clauses[i - 1].length === 1) {
      if (clauses[i - 1].length + clauses[i].length <= MAX_CAPTION_WORDS) {
        clauses.splice(i - 1, 2, clauses[i - 1].concat(clauses[i]));
      }
    }
  }
  const out = [];
  for (const clause of clauses) {
    const parts = Math.ceil(clause.length / MAX_CAPTION_WORDS);
    const size = Math.ceil(clause.length / parts);
    for (let i = 0; i < clause.length; i += size) out.push(clause.slice(i, i + size).join(" "));
  }
  return out;
}

function drawOverlay(draw) {
  const canvas = document.createElement("canvas");
  canvas.width = W;
  canvas.height = H;
  draw(canvas.getContext("2d"));
  return canvas.toDataURL("image/png");
}

// Caption: large dark text on a soft cream pill, low in the safe area.
function drawCaption(ctx, text) {
  const size = 66;
  ctx.font = fontSpec(700, size);
  ctx.direction = "rtl";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  const lines = wrapLines(ctx, text, 860);
  const lineH = Math.round(size * 1.3);
  const padX = 44;
  const padY = 26;
  const textW = Math.max(...lines.map((l) => ctx.measureText(l).width));
  const boxW = textW + padX * 2;
  const boxH = lines.length * lineH + padY * 2;
  const centerY = 1480;
  const y = centerY - boxH / 2;
  ctx.save();
  ctx.globalAlpha = 0.93;
  ctx.fillStyle = state.theme.bg || "#FBF4E9";
  ctx.beginPath();
  ctx.roundRect((W - boxW) / 2, y, boxW, boxH, 36);
  ctx.fill();
  ctx.restore();
  ctx.fillStyle = state.theme.text || "#2E2A27";
  lines.forEach((line, i) => ctx.fillText(line, W / 2, y + padY + lineH * (i + 0.5)));
}

async function createVideo() {
  if (busy) return;
  readScriptFields();
  if (!state.voiceReady) {
    showToast(t("need_voice"));
    showReadText();
    showScreen("record");
    return;
  }
  busy = true;
  showProgress(true, 0);
  try {
    await document.fonts.ready;
    const s = state.script;
    const phrases = [s.acknowledge, s.idea, s.invitation].flatMap(splitPhrases);
    const job = {
      background: state.background,
      pose: s.pose,
      question_png: drawOverlay((ctx) => drawQuestion(ctx, s.question, W, 200, 76)),
      captions: phrases.map((p) => ({
        png: drawOverlay((ctx) => drawCaption(ctx, p)),
        text: p,
      })),
    };
    if (!(await window.pywebview.api.start_video(job))) throw new Error("not started");
    const status = await waitForVideo();
    if (status.state === "done") {
      $("#video").src = await window.pywebview.api.get_video_url();
      showScreen("video");
      $("#video").play().catch(() => {});
    } else if (status.state === "cancelled") {
      showToast(t("cancelled"));
    } else {
      showToast(t("video_error"));
    }
  } catch (err) {
    console.error(err);
    showToast(t("video_error"));
  } finally {
    busy = false;
    showProgress(false);
  }
}

async function waitForVideo() {
  for (;;) {
    await new Promise((r) => setTimeout(r, 400));
    const status = await window.pywebview.api.video_status();
    if (status.state !== "running") return status;
    showProgress(true, status.progress);
  }
}

function showProgress(on, fraction = 0) {
  $("#progress").hidden = !on;
  $("#make-actions").hidden = on;
  document.querySelectorAll(".bg-option, #views .chip").forEach((b) => { b.disabled = on; });
  const pct = Math.round(fraction * 100);
  $("#bar-fill").style.width = `${pct}%`;
  $("#progress-text").textContent = t("making").replace("{p}", String(pct));
}

async function saveVideo() {
  const btn = $("#btn-save-video");
  btn.disabled = true;
  try {
    const name = await window.pywebview.api.save_video(`${t("file_prefix")} ${stamp()}`);
    showToast(t("saved_video") + name);
  } catch (err) {
    console.error(err);
    showToast(t("save_error"));
  } finally {
    btn.disabled = false;
  }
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
    screen: ["crisis", "video"].includes(state.screen) ? "make" : state.screen,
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
    if (["script", "record", "make"].includes(draft.screen)) {
      if (draft.screen === "record") showReadText();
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

function setView(view) {
  state.view = view;
  document.querySelectorAll("#views .chip").forEach((b) =>
    b.setAttribute("aria-pressed", String(b.dataset.view === view)));
  drawPreview();
}

function posePath() {
  const pose = state.script && state.script.pose;
  return state.poses.includes(pose) ? `poses/${pose}` : "character/plain_closed";
}

async function drawPreview() {
  const token = ++drawToken;
  try {
    const [bg, person] = await Promise.all([
      loadImage(`backgrounds/${state.background}`),
      loadImage(posePath()),
    ]);
    if (token !== drawToken) return false; // a newer draw started
    const canvas = $("#preview");
    const post = state.view === "post";
    canvas.classList.toggle("post", post);
    canvas.width = post ? POST_W : W;
    canvas.height = post ? POST_H : H;
    const ctx = canvas.getContext("2d");
    if (post) {
      drawPost(ctx, bg, person);
    } else {
      ctx.drawImage(bg, 0, 0, W, H);
      ctx.drawImage(person, 0, 0, W, H);
      drawQuestion(ctx, state.script.question, W, 200, 76);
    }
    return true;
  } catch (err) {
    console.error(err);
    showToast(t("load_error"));
    return false;
  }
}

function fontSpec(weight, size) {
  const font = state.theme.title_font || "Rubik";
  return `${weight} ${size}px "${font}", "Segoe UI", Arial, sans-serif`;
}

// Question card: cream, coral border, centered. Returns its bottom edge.
function drawQuestion(ctx, text, canvasW, y, size) {
  if (!text) return y;
  ctx.font = fontSpec(700, size);
  ctx.direction = "rtl";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";

  const boxW = canvasW - 120;
  let lines = wrapLines(ctx, text, boxW - 100);
  if (lines.length > 2) {
    size = Math.round(size * 0.85);
    ctx.font = fontSpec(700, size);
    lines = wrapLines(ctx, text, boxW - 100);
  }
  const lineHeight = Math.round(size * 1.3);
  const padding = Math.round(size * 0.6);
  const boxH = lines.length * lineHeight + padding * 2;
  const x = (canvasW - boxW) / 2;

  ctx.fillStyle = state.theme.bg || "#FBF4E9";
  ctx.strokeStyle = state.theme.accent || "#E4572E";
  ctx.lineWidth = 8;
  ctx.beginPath();
  ctx.roundRect(x, y, boxW, boxH, 44);
  ctx.fill();
  ctx.stroke();

  ctx.fillStyle = state.theme.text || "#2E2A27";
  lines.forEach((line, i) => {
    ctx.fillText(line, canvasW / 2, y + padding + lineHeight * (i + 0.5));
  });
  return y + boxH;
}

// Image post, 1080x1350: question card on top, her text below,
// the character at the bottom. The text shrinks until it fits above her head.
function drawPost(ctx, bg, person) {
  const s = state.script || {};
  const body = [s.acknowledge, s.idea].filter(Boolean).join(" ");
  const invite = s.invitation || "";
  const textW = 900;
  const minCharH = 980;  // never draw her smaller than this
  const maxCharH = 1400;

  // Background: fill the width, keep the middle of the tall image.
  const bgH = (bg.height / bg.width) * POST_W;
  ctx.drawImage(bg, 0, (POST_H - bgH) / 2, POST_W, bgH);

  // Measure first, draw later: find the largest text size that leaves room for her.
  const top = 60;
  const cardBottom = measureQuestion(ctx, s.question, top);
  let layout = null;
  for (let size = 44; size >= 30; size -= 2) {
    layout = layoutBody(ctx, body, invite, size, textW, cardBottom + 40);
    const charH = (POST_H - layout.bottom - 24) / (1 - HEAD_TOP);
    layout.charH = Math.min(maxCharH, Math.max(minCharH, charH));
    if (charH >= minCharH) break;
  }

  const charW = layout.charH * (person.width / person.height);
  const charTop = POST_H - layout.charH;
  ctx.drawImage(person, (POST_W - charW) / 2, charTop, charW, layout.charH);

  // A soft cream panel keeps the text readable on busy or colored backgrounds.
  const overlaps = charTop + layout.charH * HEAD_TOP < layout.bottom;
  if (state.background !== "bg_plain" || overlaps) {
    ctx.save();
    ctx.globalAlpha = 0.88;
    ctx.fillStyle = state.theme.bg || "#FBF4E9";
    ctx.beginPath();
    ctx.roundRect((POST_W - textW) / 2 - 30, cardBottom + 16, textW + 60, layout.bottom - cardBottom - 16 + 10, 36);
    ctx.fill();
    ctx.restore();
  }

  drawQuestion(ctx, s.question, POST_W, top, 64);
  drawBody(ctx, layout);
}

function measureQuestion(ctx, text, y) {
  // Same math as drawQuestion, without drawing.
  if (!text) return y;
  let size = 64;
  ctx.font = fontSpec(700, size);
  let lines = wrapLines(ctx, text, POST_W - 220);
  if (lines.length > 2) {
    size = Math.round(size * 0.85);
    ctx.font = fontSpec(700, size);
    lines = wrapLines(ctx, text, POST_W - 220);
  }
  return y + lines.length * Math.round(size * 1.3) + Math.round(size * 0.6) * 2;
}

function layoutBody(ctx, body, invite, size, width, y) {
  const lineH = Math.round(size * 1.42);
  ctx.font = fontSpec(400, size);
  const bodyLines = wrapLines(ctx, body, width);
  ctx.font = fontSpec(700, size);
  const inviteLines = wrapLines(ctx, invite, width);
  const gap = inviteLines.length ? Math.round(size * 0.6) : 0;
  const bottom = y + (bodyLines.length + inviteLines.length) * lineH + gap;
  return { size, lineH, bodyLines, inviteLines, gap, y, bottom };
}

function drawBody(ctx, l) {
  ctx.direction = "rtl";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  let y = l.y + l.lineH / 2;
  ctx.font = fontSpec(400, l.size);
  ctx.fillStyle = state.theme.text || "#2E2A27";
  for (const line of l.bodyLines) { ctx.fillText(line, POST_W / 2, y); y += l.lineH; }
  y += l.gap;
  ctx.font = fontSpec(700, l.size);
  ctx.fillStyle = state.theme.support || "#2F7F79";
  for (const line of l.inviteLines) { ctx.fillText(line, POST_W / 2, y); y += l.lineH; }
}

async function saveImage() {
  if (busy) return;
  readScriptFields();
  const btn = $("#btn-save-image");
  busy = true;
  btn.disabled = true;
  btn.textContent = t("saving");
  try {
    if (state.view !== "post") setView("post");
    await document.fonts.ready;
    if (!(await drawPreview())) return;
    const data = $("#preview").toDataURL("image/png");
    const name = await window.pywebview.api.save_png(data, `${t("file_prefix")} ${stamp()}`);
    showToast(t("saved_image") + name);
  } catch (err) {
    console.error(err);
    showToast(t("save_error"));
  } finally {
    busy = false;
    btn.disabled = false;
    btn.textContent = t("save_image");
  }
}

function stamp() {
  const d = new Date();
  const two = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())} ${two(d.getHours())}-${two(d.getMinutes())}`;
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
