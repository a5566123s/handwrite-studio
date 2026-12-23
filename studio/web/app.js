"use strict";

const $ = (id) => document.getElementById(id);
const all = (selector) => [...document.querySelectorAll(selector)];
const copy = (value) => JSON.parse(JSON.stringify(value));
const cleanText = (text) => text.replace(/\{[^}]*\}/g, "");
const projectId = new URLSearchParams(location.search).get("project") || "";
const projectPrefix = projectId ? "/projects/" + encodeURIComponent(projectId) : "";
const palettes = {
  dark: ["#ef987b", "#79b1ed", "#90ceae", "#dfaeed", "#edce83", "#79cbd2", "#e599be", "#b7b1f6"],
  light: ["#a53d24", "#245895", "#206247", "#743e87", "#805200", "#1d6171", "#90365f", "#4b46a0"],
};
const fieldCopy = {
  fontsize: ["字号", "控制文字大小。"],
  primarycolour: ["正文颜色", "书写扫过后留下的正文颜色。"],
  outlinecolour: ["描边颜色", "文字边缘的颜色。描边宽度为零时不显示。"],
  backcolour: ["阴影颜色", "文字投影的颜色。阴影距离为零时不显示。"],
  outline: ["描边宽度", "文字轮廓边线的粗细，填 0 关闭。"],
  shadow: ["阴影距离", "文字投影的偏移量，填 0 关闭。"],
  alignment: ["对齐位置", "选择字幕在画面中的锚点。"],
  marginl: ["左边距", "左对齐时，与画面左边的距离。"],
  marginr: ["右边距", "右对齐时，与画面右边的距离。"],
  marginv: ["垂直边距", "顶部或底部对齐时，与对应画面边缘的距离。"],
  spacing: ["字间距", "每两个字之间额外留出的距离。"],
  scalex: ["横向缩放（%）", "100 为原始宽度。"],
  scaley: ["纵向缩放（%）", "100 为原始高度。"],
  bold: ["粗体"],
  italic: ["斜体"],
  underline: ["下划线"],
  strikeout: ["删除线"],
  color: ["金带颜色", "笔尖扫过时短暂显示的颜色。"],
  trail_ms: ["金带停留（毫秒）", "数值越大，写过的笔画保留金色越久。"],
  max_arc_fraction: ["金带长度上限比例", "限制金带占当前已写笔画长度的比例。0.30 表示 30%。"],
  kMinWidthY: ["横笔宽度", "控制 KAGE 明朝横笔的基础厚度。"],
  kMinWidthT: ["竖笔宽度", "控制 KAGE 明朝竖笔的基础厚度。"],
  kWidth: ["黑体笔宽", "控制 KAGE 黑体的基础笔宽。调整后会重新检查字形。"],
  step: ["路径采样间隔", "间隔越小，笔锋沿路径的采样越密，通常生成越慢。"],
  sides: ["笔锋圆弧边数", "边数越多，笔锋圆弧越平滑，也可能增加输出大小。"],
  fit_margin: ["覆盖余量倍率", "为笔锋扫掠留出的覆盖余量，1 表示原始计算尺寸。"],
  max_fit_passes: ["最大拟合次数", "限制为覆盖完整笔画而重复调整笔锋的次数。"],
};
const alignments = ["左下", "下方居中", "右下", "左侧居中", "画面中央", "右侧居中", "左上", "上方居中", "右上"];
const configCopy = {
  gold: ["金色笔锋", "调整随笔尖移动的金带颜色、长度和停留时间。"],
  kage: ["KAGE 明朝笔宽", "用于选择了 KAGE 明朝的轨道。"],
  gothic: ["KAGE 黑体笔宽", "用于选择了 KAGE 黑体的轨道。"],
  sweep: ["笔锋扫掠", "高级选项。控制笔锋沿笔画铺开时的精度和覆盖。"],
};
const variantLabels = {"-g": "中文汉字", default: "日文汉字", kana: "日文假名", latin: "英文字母与标点"};
const eventLabels = {dialogue: "对白", comment: "注释"};
const presetLabels = {ultrafast: "极快", superfast: "超快", veryfast: "很快", faster: "较快",
  fast: "快", medium: "均衡", slow: "慢", slower: "较慢", veryslow: "很慢", placebo: "最慢"};
const state = {
  style: "", settings: {styles: {}, config: {}}, selectedEvent: null,
  glyph: null, picked: [], draft: null, report: null, saving: false, validating: 0, previewing: 0,
};

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  return element;
}

function button(text, fn, className = "") {
  const element = node("button", text, className);
  element.type = "button";
  element.addEventListener("click", fn);
  return element;
}

function status(id, message, error = false) {
  $(id).textContent = message;
  $(id).classList.toggle("error", error);
}

async function api(path, data, signal) {
  const route = ["/api/import", "/api/projects", "/api/pick-video"].includes(path) ? path : projectPrefix + path;
  const response = await fetch(route, data === undefined ? {signal} : {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(data), signal,
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || result.errors?.join(" · ") || "请求失败");
  return result;
}

function tab(name) {
  for (const tabButton of all(".tab")) {
    const active = tabButton.dataset.tab === name;
    tabButton.classList.toggle("active", active);
    tabButton.setAttribute("aria-pressed", active);
  }
  $("style-page").hidden = name !== "style";
  $("glyph-page").hidden = name !== "glyph";
  $("project-page").hidden = name !== "project";
  if (name === "style") scheduleFrame(30);
  else previewVideo.pause();
  if (name === "glyph" && !state.glyph) {
    const first = state.library?.glyphs.find((g) => g.variant === "default" && g.status === "provisional");
    if (first) openGlyph(first);
  }
}

function settings(forceSource = false) {
  const mode = forceSource ? "source" : $("mode").value;
  return {...copy(state.settings), mode, styles: copy(state.settings.styles)};
}

function bgrToRgb(value) {
  const digits = value.replace(/&H|&/gi, "").padStart(8, "0").slice(-6);
  return "#" + digits.slice(4, 6) + digits.slice(2, 4) + digits.slice(0, 2);
}

function addField(container, field, value, write) {
  const [name, help] = fieldCopy[field] || [field, ""];
  const wrapper = node("div", undefined, "field");
  const label = node("label", name);
  const id = container.id + "-" + field;
  label.htmlFor = id;
  wrapper.append(label);
  let entry;
  if (field === "alignment") {
    entry = node("select");
    for (const [index, position] of alignments.entries()) {
      entry.append(new Option(position + "（" + (index + 1) + "）", String(index + 1)));
    }
  } else {
    entry = node("input");
    entry.type = typeof value === "number" || field === "spacing" || /^-?\d+(\.\d+)?$/.test(value) &&
      !field.endsWith("colour") ? "number" : "text";
    if (entry.type === "number") entry.step = "any";
    entry.spellcheck = false;
  }
  entry.id = id;
  entry.value = value;
  if (field.endsWith("colour") || field === "color") {
    wrapper.classList.add("color-field");
    const pair = node("span", undefined, "color-entry");
    const picker = node("input");
    picker.type = "color";
    picker.setAttribute("aria-label", name + "取色");
    picker.value = bgrToRgb(String(value));
    picker.addEventListener("input", () => {
      const [r, g, b] = picker.value.slice(1).match(/../g);
      const alpha = /^&H([a-f\d]{2})[a-f\d]{6}/i.exec(entry.value)?.[1] || "00";
      entry.value = "&H" + (alpha + b + g + r).toUpperCase();
      write(entry.value);
    });
    entry.addEventListener("change", () => { picker.value = bgrToRgb(entry.value); });
    pair.append(picker, entry);
    wrapper.append(pair);
  } else {
    wrapper.append(entry);
  }
  if (help) {
    const description = node("small", help, "help");
    description.id = id + "-help";
    entry.setAttribute("aria-describedby", description.id);
    wrapper.append(description);
  }
  entry.addEventListener("input", () => write(entry.value));
  container.append(wrapper);
}

function drawStyle() {
  const type = state.style;
  const row = state.source.styles[type];
  const names = editableStyles();
  const editable = Boolean(row && names.includes(type));
  $("mode-help").textContent = "沿用原字幕排版，并应用当前的样式调整。";
  $("style-help").textContent = editable
    ? "从下方选择轨道。带行内定位的字幕会优先沿用原位置。ASS 完整色值的前两位表示透明度，00 为不透明，FF 为全透明。"
    : "在工程页把要书写的字幕样式设为中文或日文，再回到这里调整样式。";
  $("fixed-style").hidden = !editable;
  $("reset-style").disabled = !editable;
  $("style-switch").replaceChildren(...names.map((key) => {
    const select = button(key, () => { state.style = key; drawStyle(); });
    select.setAttribute("aria-pressed", key === type);
    return select;
  }));
  $("style-fields").replaceChildren();
  $("fixed-fields").replaceChildren();
  $("style-source-field").hidden = !projectId || !editable;
  const staticFont = state.source.staticFonts?.[type];
  $("style-static-font").hidden = !staticFont;
  $("style-static-font").textContent = staticFont ? "静态字体 · " + staticFont + "，用于标点等静态文字。" : "";
  if (!editable) return;
  if (projectId) fillSources($("style-source"), state.source.glyphSources.styles[type] || "", true);
  const changes = state.settings.styles[type] ||= {};
  for (const field of state.source.editable) {
    addField($("style-fields"), field, changes[field] ?? row[field], (value) => {
      if (String(value) === row[field]) delete changes[field];
      else changes[field] = value;
      settingsChanged();
    });
  }
  $("fixed-fields").replaceChildren(...state.source.fixed.flatMap((field) => [
    node("dt", fieldCopy[field][0]), node("dd", Number(row[field]) ? "开启" : "关闭"),
  ]));
  all("#style-fields input, #style-fields select").forEach((el) => { el.disabled = false; });
}

function drawConfig() {
  const duration = state.settings.writingDurationMs;
  $("writing-duration").hidden = !projectId || state.source.canLegacy !== false;
  $("gold-toggle").hidden = !projectId || !state.source.canToggleGold;
  $("gold-enabled").checked = state.settings.goldEnabled !== false;
  $("outline-gradient").hidden = $("writing-duration").hidden;
  $("outline-gradient-enabled").checked = state.settings.outlineGradient === true;
  $("writing-duration-enabled").checked = duration != null;
  $("writing-duration-ms").disabled = duration == null;
  $("writing-duration-ms").value = duration ?? 500;
  const open = new Set(all("#config-fields details[open]").map((el) => el.dataset.section));
  $("config-fields").replaceChildren();
  for (const [section, defaults] of Object.entries(state.source.config)) {
    const details = node("details", undefined, "config-group");
    details.dataset.section = section;
    if (section === "gold") details.hidden = !$("gold-enabled").checked;
    details.open = open.has(section) || section === "gold";
    const fields = node("div", undefined, "fields");
    fields.id = "config-" + section;
    const changes = state.settings.config[section] ||= {};
    for (const [field, value] of Object.entries(defaults)) {
      addField(fields, field, changes[field] ?? value, (next) => {
        if (String(next) === String(value)) delete changes[field];
        else changes[field] = next;
        settingsChanged(section === "gothic");
      });
    }
    const [name, help] = configCopy[section];
    details.append(node("summary", section === "gold" && state.source.canToggleGold ? "笔锋参数" : name), node("p", help, "help panel-help"), fields);
    $("config-fields").append(details);
  }
}

function drawEvents() {
  const filter = $("event-filter").value;
  const events = state.source.events.filter((event) => !filter || event.style === filter);
  $("event-count").textContent = events.length + " 条";
  $("events").replaceChildren(...events.map((event) => {
    const row = button(undefined, (click) => pickEvent(event, true, click.shiftKey), "list-row");
    row.setAttribute("aria-pressed", state.selectedEvent === event);
    row.title = [event.row, eventLabels[event.kind], event.text].filter(Boolean).join(" · ");
    const meta = node("span", undefined, "row-meta");
    const timing = event.timing ? (event.timing === "karaoke" ? " · 原轴" : " · 均分") : "";
    meta.append(node("span", (event.row ? event.style : event.style + " · " + eventLabels[event.kind]) + timing, "tag"),
      node("span", event.start.slice(2), "muted"));
    row.append(meta, node("div", cleanText(event.text), "row-text"));
    return row;
  }));
}

function seconds(value) { return Number(value).toFixed(2); }

const previewVideo = $("video");
let previewClip;
let previewTimer;
let previewAbort;

function syncScrub(time) {
  if (time !== undefined) $("scrub").value = time;
  const label = seconds($("scrub").value) + " / " + seconds($("scrub").max) + " 秒";
  $("time").value = label;
  $("scrub").setAttribute("aria-valuetext", label);
}

function paintRange() {
  const bar = $("scrub");
  const percent = id => Math.max(0, Math.min(100, Number($(id).value) / Number(bar.max) * 100)) + "%";
  bar.style.setProperty("--in-point", percent("start"));
  bar.style.setProperty("--out-point", percent("end"));
}

function invalidateClip() {
  clearTimeout(previewTimer);
  previewAbort?.abort();
  ++state.previewing;
  showStill();
  paintRange();
}

function setScrubRange(start, end) {
  if (end <= start) return;
  $("scrub").min = start;
  $("scrub").max = end;
  syncScrub();
}

function syncPlayback() {
  const playing = previewClip && !previewVideo.paused && !previewVideo.ended;
  $("preview-play").textContent = playing ? "暂停" : "播放";
  $("preview-fullscreen").hidden = !previewClip || !document.fullscreenEnabled;
  if (previewClip) {
    const elapsed = previewVideo.currentSrc === previewVideo.src ? previewVideo.currentTime : 0;
    syncScrub(previewVideo.ended ? previewClip.end : previewClip.start + elapsed);
  }
}

function showStill() {
  previewClip = undefined;
  previewVideo.pause();
  previewVideo.hidden = true;
  $("still").hidden = !$("still").getAttribute("src");
  $("screen-empty").hidden = !$("still").hidden;
  syncPlayback();
}

function playPreview() {
  previewVideo.play().catch((error) => {
    if (error.name !== "AbortError") status("preview-status", "无法播放预览 · " + error.message, true);
  });
}

function pickEvent(event, switchStyle, extend = false, keep = false) {
  previewAbort?.abort();
  ++state.previewing;
  showStill();
  state.selectedEvent = event;
  if (switchStyle) { state.style = event.style; drawStyle(); }
  if (!keep) {
    const lo = extend ? Math.min(Number($("start").value), event.fromSec) : event.fromSec;
    const hi = extend ? Math.max(Number($("end").value), event.toSec) : event.toSec;
    $("start").value = seconds(lo);
    $("end").value = seconds(Math.min(Number($("scrub").max), hi));
  }
  paintRange();
  for (const id of ["scrub", "preview-play", "set-start", "set-end"]) $(id).disabled = false;
  syncScrub(Math.max(event.fromSec, event.toSec - .12));
  drawEvents();
  scheduleFrame(40);
}

function scheduleFrame(ms = 400) {
  clearTimeout(previewTimer);
  if (state.selectedEvent && (projectId || state.source?.video) && !$("style-page").hidden) {
    previewTimer = setTimeout(() => renderPreview(true), ms);
  }
}

async function renderPreview(still, play = false) {
  clearTimeout(previewTimer);
  const start = Number($(still ? "scrub" : "start").value);
  const end = still ? start : Number($("end").value);
  if (!still && (!Number.isFinite($("start").valueAsNumber) || !Number.isFinite($("end").valueAsNumber) ||
      start < 0 || end > Number($("scrub").max) + .005)) {
    status("preview-status", "请在全片时长内填写开始和结束时间", true);
    return;
  }
  if (!still && end <= start) {
    status("preview-status", "预览结束时间必须大于开始时间", true);
    return;
  }
  previewVideo.pause();
  previewAbort?.abort();
  previewAbort = new AbortController();
  const id = ++state.previewing;
  try {
    if (state.preparing) {
      status("preview-status", "正在准备工程字形，完成后自动渲染。首次拟合可能需要几分钟…");
      await state.preparing;
      if (id !== state.previewing) return;
    }
    status("preview-status", still ? "正在渲染单帧…" : "正在渲染视频…");
    // A half-open still window uses the frame at or before this time.
    const response = await api("/api/preview", {settings: settings(), size: Number($("size").value), still,
      start, end}, previewAbort.signal);
    if (id !== state.previewing) return;
    if (still) {
      if ($("still").getAttribute("src") !== response.url) $("still").src = response.url;
      showStill();
    } else {
      previewClip = {start: response.start, end: response.end};
      $("screen-empty").hidden = $("still").hidden = true;
      previewVideo.hidden = false;
      if (previewVideo.getAttribute("src") !== response.url) previewVideo.src = response.url;
      else previewVideo.currentTime = 0;
      syncScrub(previewClip.start);
      syncPlayback();
      if (play) {
        playPreview();
      }
    }
    status("preview-status", (response.cached ? "缓存 · " : "") +
      (still ? seconds(response.start) + " 秒" : response.frames + " 帧 · 丢帧 " + response.drop) +
      " · 耗时 " + response.seconds.toFixed(2) + " 秒");
  } catch (error) {
    if (error.name !== "AbortError" && id === state.previewing) status("preview-status", error.message, true);
  }
}

function links(id, result) {
  const downloads = [["下载书写版 ASS", result.url], ["下载源 ASS 副本", result.sourceUrl]];
  $(id).replaceChildren(...downloads.filter(([, url]) => url).map(([text, url]) => {
    const link = node("a", text, "download");
    link.href = url;
    return link;
  }));
}

async function job(endpoint, payload, progress) {
  const {job: id} = await api(endpoint, payload);
  while (true) {
    const update = await api("/api/job?id=" + id);
    progress(update.message);
    if (update.state === "done") return update.result;
    if (update.state === "failed") throw new Error(update.message);
    await new Promise((resolve) => setTimeout(resolve, 300));
  }
}

const burnStorageKey = "handwrite-burn-job" + projectPrefix;
let activeBurn = null;

function openBurn() {
  $("burn-panel").hidden = false;
  $("burn").setAttribute("aria-expanded", "true");
}

function burnProgress(task) {
  const running = task.state === "queued" || task.state === "running";
  $("burn-options").disabled = running;
  $("burn-cancel").hidden = !running;
  $("burn-cancel").disabled = !!task.cancelRequested;
  const progress = task.progress;
  const meter = $("burn-meter");
  if (task.state === "done") meter.value = 1;
  else if (progress?.totalFrames) meter.value = progress.frame / progress.totalFrames;
  else if (progress?.duration) meter.value = progress.seconds / progress.duration;
  else meter.removeAttribute("value");
  const stats = progress ? " · " + progress.frame + (progress.totalFrames ? "/" + progress.totalFrames : "") +
    " 帧 · " + progress.seconds.toFixed(2) + (progress.duration ? "/" + progress.duration.toFixed(2) : "") + " 秒" : "";
  const result = task.result;
  const completed = result ? " · " + (result.bytes / (1024 ** 2)).toFixed(2) + " MiB · " +
    result.elapsed.toFixed(2) + " 秒 · 画质 " + result.crf + " · 编码速度 " + presetLabels[result.preset] : "";
  status("burn-status", (task.cancelRequested && running ? "正在取消…" : task.message) + stats + completed,
    task.state === "failed");
  const log = $("burn-log");
  const bottom = log.scrollHeight - log.scrollTop - log.clientHeight < 24;
  log.textContent = (task.logs || []).join("\n");
  if (bottom) log.scrollTop = log.scrollHeight;
  if (task.state === "failed" && task.logs?.length) $("burn-log-box").open = true;
  if (result) {
    const movie = node("a", "播放 " + result.name, "download");
    movie.href = result.url;
    movie.target = "_blank";
    movie.rel = "noopener";
    const download = node("a", "下载 MP4", "download");
    download.href = result.url;
    download.download = result.name;
    const ass = node("a", "下载本次书写版 ASS", "download");
    ass.href = result.assUrl;
    $("burn-links").replaceChildren(movie, download, ass);
  }
  return running;
}

async function followBurn(id) {
  activeBurn = id;
  sessionStorage.setItem(burnStorageKey, id);
  openBurn();
  $("burn-task").hidden = false;
  try {
    while (burnProgress(await api("/api/job?id=" + id))) {
      await new Promise((resolve) => setTimeout(resolve, 450));
    }
  } finally {
    activeBurn = null;
    sessionStorage.removeItem(burnStorageKey);
    $("burn-options").disabled = false;
    $("burn-cancel").hidden = true;
  }
}

$("burn").addEventListener("click", () => {
  openBurn();
  $("burn-panel").scrollIntoView({block: "nearest"});
  if (!activeBurn) $("burn-video").focus({preventScroll: true});
});
$("burn-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  $("burn-task").hidden = false;
  $("burn-links").replaceChildren();
  $("burn-log-box").open = false;
  burnProgress({state: "queued", message: "正在提交压制任务…"});
  try {
    const {job: id} = await api("/api/burn", {
      settings: settings(), video: $("burn-video").value.trim(),
      crf: Number($("burn-crf").value), preset: $("burn-preset").value,
    });
    await followBurn(id);
  } catch (error) {
    burnProgress({state: "failed", message: error.message});
  }
});
$("burn-cancel").addEventListener("click", async () => {
  if (!activeBurn) return;
  $("burn-cancel").disabled = true;
  try {
    await api("/api/burn/cancel", {job: activeBurn});
  } catch (error) {
    status("burn-status", error.message, true);
    $("burn-cancel").disabled = false;
  }
});

function drawLibrary() {
  const filter = $("search").value.trim().toLowerCase();
  const variant = $("variant").value;
  const statusFilter = $("filter-status").value;
  const source = $("library-source").value;
  const results = state.library.glyphs.filter((g) => (!source || (g.source || "mincho") === source) &&
    (!variant || g.variant === variant) &&
    (!statusFilter || g.status === statusFilter) && (!filter || g.char.includes(filter) || g.id.includes(filter)));
  $("glyph-count").textContent = results.length + " 字";
  $("missing-title").textContent = "缺失单元 · " + state.library.missing.length;
  $("missing").textContent = state.library.missing.map((g) => variantLabels[g.variant] + " " + g.id).join("、") || "全部字形均有单元数据。";
  $("glyphs").replaceChildren(...results.map((g) => {
    const option = button(undefined, () => openGlyph(g), "list-row");
    option.disabled = !g.editable;
    option.setAttribute("aria-pressed", state.glyph?.char === g.char && state.glyph.variant === g.variant &&
      state.glyph.glyphSource === (g.source || "mincho"));
    const row = node("span", undefined, "row-meta");
    const id = node("span");
    id.append(node("span", g.char, "glyph-char"), node("span",
      (g.source === "gothic" ? "黑体 · " : "") + variantLabels[g.variant] + " " + g.id, "glyph-id"));
    row.append(id, node("span", preparationLabels[g.status] || g.status, "tag"));
    option.append(row);
    return option;
  }));
}

let glyphRequest = 0;
async function openGlyph(glyph) {
  const id = ++glyphRequest;
  try {
    const query = new URLSearchParams({variant: glyph.variant, char: glyph.char, source: glyph.source || "mincho"});
    const data = await api("/api/glyph?" + query);
    if (id !== glyphRequest) return;
    state.glyph = data;
    state.draft = copy(data.ops);
    state.picked = [];
    state.report = null;
    $("glyph-title").textContent = data.char + " · " + data.id +
      (data.glyphSource === "gothic" ? " · KAGE 黑体" : "");
    drawGlyphStatus(data.status);
    $("glyph-subtitle").textContent = data.affected.length ? "本片使用 · " + data.affected.join("、") : "本片未使用这个字形";
    drawLibrary();
    showDraft();
    validateGlyph();
  } catch (error) {
    $("save-panel").hidden = false;
    status("save-status", error.message, true);
  }
}

function transform(bounds, width) {
  const [x1, y1, x2, y2] = bounds;
  const scale = (width-72) / Math.max(x2-x1, y2-y1);
  return ([x, y]) => [width/2+(x-(x1+x2)/2)*scale, width/2+(y-(y1+y2)/2)*scale];
}

function polygon(geometry, at) {
  const drawing = new Path2D();
  if (geometry.type === "GeometryCollection") {
    for (const child of geometry.geometries) drawing.addPath(polygon(child, at));
    return drawing;
  }
  const polygons = geometry.type === "Polygon" ? [geometry.coordinates] :
    geometry.type === "MultiPolygon" ? geometry.coordinates : [];
  for (const poly of polygons) for (const ring of poly) {
    const [first, ...rest] = ring;
    drawing.moveTo(...at(first));
    for (const pt of rest) drawing.lineTo(...at(pt));
    drawing.closePath();
  }
  return drawing;
}

function trace(ctx, at, points, color, width, dashed = false) {
  if (!points.length) return;
  ctx.beginPath();
  ctx.moveTo(...at(points[0]));
  for (const pt of points.slice(1)) ctx.lineTo(...at(pt));
  ctx.strokeStyle = color;
  ctx.lineWidth = width;
  ctx.setLineDash(dashed ? [8, 6] : []);
  ctx.stroke();
  ctx.setLineDash([]);
}

function labelPoint(ctx, [x, y], text, color, halo, occupied) {
  ctx.beginPath();
  ctx.arc(x, y, 3.5, 0, Math.PI*2);
  ctx.fillStyle = color;
  ctx.fill();
  const offsets = [[8, -7], [8, 15], [-24, -7], [-24, 15], [15, 24], [1, -23]];
  const offset = offsets.find(([dx, dy]) =>
    occupied.every(([lx, ly]) => Math.abs(lx-x-dx) > 19 || Math.abs(ly-y-dy) > 15)) || offsets[0];
  const point = [x+offset[0], y+offset[1]];
  occupied.push(point);
  ctx.font = "bold 14px system-ui";
  ctx.lineWidth = 3;
  ctx.strokeStyle = halo;
  ctx.strokeText(text, ...point);
  ctx.fillText(text, ...point);
}

let hitTargets = [];
function drawBoards() {
  const canvas = $("board");
  const refCanvas = $("reference");
  const ctx = canvas.getContext("2d");
  const reference = refCanvas.getContext("2d");
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  reference.clearRect(0, 0, refCanvas.width, refCanvas.height);
  if (!state.glyph) return;
  const palette = palettes[document.documentElement.dataset.theme];
  const theme = getComputedStyle(canvas);
  const halo = theme.getPropertyValue("--board-halo");
  const selected = theme.getPropertyValue("--board-selected");
  const skeleton = theme.getPropertyValue("--board-skeleton");
  const data = state.glyph;
  const at = transform(data.bounds, canvas.width);
  const visible = (layer) => $("show-" + layer).checked;
  if (visible("outline")) {
    ctx.fillStyle = theme.getPropertyValue("--board-outline");
    ctx.fill(polygon(data.outline, at), "evenodd");
  }
  const occupied = [];
  hitTargets = data.units.map((unit) => {
    const path = polygon(unit.outline, at);
    const color = palette[(unit.id-1) % palette.length];
    const picked = state.picked.includes(unit.id);
    if (visible("units")) {
      ctx.globalAlpha = picked ? .95 : .58;
      ctx.fillStyle = color;
      ctx.fill(path, "evenodd");
      ctx.globalAlpha = 1;
      if (picked) { ctx.strokeStyle = selected; ctx.lineWidth = 2; ctx.stroke(path); }
    }
    if (visible("native")) trace(ctx, at, unit.native, skeleton, 1.4);
    return {id: unit.id, path, unit, color};
  });
  if (visible("parts")) {
    const paths = state.report?.parts?.length ? state.report.parts :
      state.draft.strokes.map((stroke) => stroke.map((part) => part.flatMap((signed) => {
        const trail = data.units.find((unit) => unit.id === Math.abs(signed)).native;
        return signed < 0 ? [...trail].reverse() : trail;
      })));
    for (const [n, stroke] of paths.entries()) for (const part of stroke) {
      trace(ctx, at, part, palette[n % palette.length], 3.2);
    }
  }
  if (visible("units") || visible("native")) for (const target of hitTargets) {
    labelPoint(ctx, at(target.unit.native[0]), "U" + target.id, target.color, halo, occupied);
  }
  if (visible("reference") && data.referenceBounds) {
    const refAt = transform(data.referenceBounds, refCanvas.width);
    const labels = [];
    for (const [index, points] of data.referencePaths.entries()) {
      const color = palette[index % palette.length];
      trace(reference, refAt, points, color, 3, true);
      labelPoint(reference, refAt(points[0]), "R" + (index+1), color, halo, labels);
    }
  }
}

function pickUnit(id) {
  if (state.picked.includes(id)) state.picked = state.picked.filter((value) => value !== id);
  else state.picked.push(id);
  showDraft();
}

function move(list, index, step) {
  if (index+step < 0 || index+step >= list.length) return false;
  [list[index], list[index+step]] = [list[index+step], list[index]];
  return true;
}

function drawStrokes() {
  $("stroke-count").textContent = state.draft.strokes.length + " 笔";
  $("strokes").replaceChildren(...state.draft.strokes.map((stroke, index) => {
    const row = node("div", undefined, "stroke");
    const title = node("div", undefined, "stroke-label");
    const moveButtons = node("span", undefined, "actions");
    for (const [symbol, delta] of [["↑", -1], ["↓", 1]]) {
      const control = button(symbol, () => {
        if (move(state.draft.strokes, index, delta)) edited();
      });
      control.setAttribute("aria-label", "第 " + (index+1) + " 笔" + (delta < 0 ? "上移" : "下移"));
      control.disabled = index+delta < 0 || index+delta >= state.draft.strokes.length;
      moveButtons.append(control);
    }
    title.append(node("strong", "第 " + (index+1) + " 笔"), moveButtons);
    row.append(title);
    for (const [p, part] of stroke.entries()) {
      const partRow = node("div", undefined, "part");
      partRow.append(node("span", "第 " + (p+1) + " 段", "part-index"));
      for (const [i, signed] of part.entries()) {
        const id = Math.abs(signed);
        const routed = i > 0 && state.draft.reroute.includes(Math.abs(part[i-1]) + ">" + id);
        if (routed) partRow.append(node("span", "↝", "muted"));
        const chip = button((signed < 0 ? "−" : "") + "U" + id, () => pickUnit(id), "unit");
        chip.setAttribute("aria-pressed", state.picked.includes(id));
        partRow.append(chip);
      }
      row.append(partRow);
    }
    return row;
  }));
}

function locate(id) {
  for (const [s, stroke] of state.draft.strokes.entries()) for (const [p, part] of stroke.entries()) {
    const i = part.findIndex((n) => Math.abs(n) === id);
    if (i >= 0) return {s, p, i, part, stroke};
  }
  return null;
}

function selectedPair() {
  if (state.picked.length !== 2) return null;
  const a = locate(state.picked[0]);
  const b = locate(state.picked[1]);
  if (a.s !== b.s) return null;
  if (a.part === b.part && b.i === a.i+1) return {a, b};
  if (b.p === a.p+1 && a.i === a.part.length-1 && b.i === 0) return {a, b, lifted: true};
  return null;
}

function showDraft() {
  if (!state.draft) return;
  const n = state.picked.length;
  const pair = selectedPair();
  $("selection").textContent = n ? state.picked.map((id) => "U" + id).join(" → ") : "在图中或笔画列表里依次选取单元。";
  $("group").disabled = !n;
  $("reverse").disabled = !n;
  $("clear").disabled = !n;
  $("up-unit").disabled = n !== 1 || locate(state.picked[0]).i === 0;
  $("down-unit").disabled = n !== 1 || locate(state.picked[0]).i === locate(state.picked[0]).part.length-1;
  $("lift").disabled = !pair || pair.lifted;
  $("route").disabled = !pair;
  $("connect").disabled = !pair;
  drawStrokes();
  drawBoards();
}

function edited() {
  const adjacent = new Set(state.draft.strokes.flatMap((stroke) => stroke.flatMap((part) =>
    part.slice(1).map((id, n) => Math.abs(part[n]) + ">" + Math.abs(id)))));
  state.draft.reroute = state.draft.reroute.filter((id) => adjacent.has(id));
  state.report = null;
  showDraft();
  validateGlyph();
}

function groupSelected() {
  const targets = state.picked.map((id) => locate(id));
  const first = Math.min(...targets.map((target) => target.s));
  const newPart = targets.map((target) => target.part[target.i]);
  const original = state.draft.strokes;
  const remaining = (stroke) => stroke.map((part) => part.filter((id) => !state.picked.includes(Math.abs(id))))
    .filter((part) => part.length);
  const before = original.slice(0, first+1).map(remaining).filter((stroke) => stroke.length);
  const after = original.slice(first+1).map(remaining).filter((stroke) => stroke.length);
  state.draft.strokes = [...before, [newPart], ...after];
  edited();
}

function joinSelected(action) {
  const pair = selectedPair();
  if (!pair) return;
  const {a, b} = pair;
  const edge = state.picked.join(">");
  if (action === "lift") a.stroke.splice(a.p, 1, a.part.slice(0, b.i), a.part.slice(b.i));
  else if (pair.lifted) a.stroke.splice(a.p, 2, [...a.part, ...b.part]);
  state.draft.reroute = state.draft.reroute.filter((key) => key !== edge);
  if (action === "reroute") state.draft.reroute.push(edge);
  edited();
}

const gateNames = {reference: "参考字形", count: "笔数一致", unique: "单元完整且无重复",
  order: "笔顺一致", direction: "书写方向与进度", bridges: "连接线在墨迹内", outline: "轮廓重合度与覆盖率"};

function drawGate(report) {
  const verdict = $("verdict");
  verdict.dataset.result = report ? (report.passed ? "pass" : "fail") : "";
  verdict.textContent = report ? (report.passed ? "通过" : "未通过") : "校验中…";
  verdict.className = "tag " + (report ? (report.passed ? "pass" : "fail") : "");
  $("checks").replaceChildren(...Object.entries(gateNames).map(([name, label]) => {
    const ok = report?.checks?.[name];
    const row = node("li");
    const measurements = name === "outline" && report?.audit?.iou === 1 ? " · 1 / 100%" :
      name === "bridges" && report?.audit?.falseMerges === 0 ? " · 0" : "";
    row.append(node("span", label), node("span", (ok == null ? "—" : ok ? "通过" : "未通过") +
      measurements, ok == null ? "muted" : ok ? "pass" : "fail"));
    return row;
  }));
  $("gate-errors").replaceChildren(...(report?.errors || []).map((err) => node("li", err)));
  $("save").disabled = !report?.passed || state.saving ||
    (state.glyph?.status !== "repair" && JSON.stringify(state.draft) === JSON.stringify(state.glyph?.ops));
}

let gateTimer;
function validateGlyph() {
  clearTimeout(gateTimer);
  const id = ++state.validating;
  drawGate(null);
  gateTimer = setTimeout(async () => {
    try {
      const {variant, char, glyphSource} = state.glyph;
      const report = await api("/api/gates", {variant, char, glyphSource, settings: settings(true), ops: state.draft});
      if (id !== state.validating) return;
      state.report = report;
      drawGate(report);
      drawBoards();
    } catch (error) {
      if (id === state.validating) drawGate({passed: false, errors: [error.message]});
    }
  }, 110);
}

async function saveGlyph() {
  if (state.saving || !state.report?.passed) return;
  const {variant, char, glyphSource, savedAt} = state.glyph;
  const ops = copy(state.draft);
  state.saving = true;
  drawGate(state.report);
  $("save-panel").hidden = false;
  $("saved-exports").replaceChildren();
  status("save-status", "正在保存并重建…");
  try {
    const result = await job("/api/save", {variant, char, glyphSource, ops, revision: savedAt, settings: settings(true)},
      (message) => status("save-status", message));
    await refreshLibrary();
    if (state.glyph?.variant === variant && state.glyph.char === char && state.glyph.glyphSource === glyphSource) {
      state.glyph.savedAt = result.savedAt;
      state.glyph.ops = ops;
      drawGlyphStatus("manual");
    }
    links("saved-exports", result);
    if (result.affected.length) {
      $("saved-exports").append(button("预览受影响字幕", () => {
        $("mode").value = "source";
        tab("style");
        pickEvent(state.source.events.find((event) => event.row === result.affected[0]), true);
        if (result.inkTime != null) syncScrub(result.inkTime);
      }));
    }
    status("save-status", (result.url ? "已保存并重建 " : "字形已入库 ") + char +
      (result.affected.length ? " · " + result.affected.join("、") : ""));
  } catch (error) {
    status("save-status", error.message, true);
  } finally {
    state.saving = false;
    drawGate(state.report);
  }
}

all(".tab").forEach((el) => el.addEventListener("click", () => tab(el.dataset.tab)));
all(".layers input").forEach((el) => el.addEventListener("change", drawBoards));
$("event-filter").addEventListener("change", drawEvents);
$("compact").addEventListener("change", () => {
  if (["light", "fast", "paired"].includes($("compact").value)) state.settings.compact = $("compact").value;
  else if ($("compact").value === "exact") state.settings.compact = true;
  else delete state.settings.compact;
  settingsChanged();
});
$("mode").addEventListener("change", () => { drawStyle(); settingsChanged(); });
$("reset-style").addEventListener("click", () => { state.settings.styles[state.style] = {}; drawStyle(); settingsChanged(); });
$("gold-enabled").addEventListener("change", ({target}) => {
  if (target.checked) delete state.settings.goldEnabled;
  else state.settings.goldEnabled = false;
  drawConfig();
  settingsChanged();
});
$("outline-gradient-enabled").addEventListener("change", ({target}) => {
  if (target.checked) state.settings.outlineGradient = true;
  else delete state.settings.outlineGradient;
  settingsChanged();
});
$("writing-duration-enabled").addEventListener("change", (event) => {
  const input = $("writing-duration-ms");
  input.disabled = !event.target.checked;
  if (input.disabled) delete state.settings.writingDurationMs;
  else state.settings.writingDurationMs = input.valueAsNumber;
  settingsChanged();
});
$("writing-duration-ms").addEventListener("input", ({target}) => {
  if (!target.validity.valid || !Number.isSafeInteger(target.valueAsNumber)) return;
  state.settings.writingDurationMs = target.valueAsNumber;
  settingsChanged();
});
$("writing-duration-ms").addEventListener("blur", ({target}) => {
  target.value = state.settings.writingDurationMs ?? 500;
});
$("reset-config").addEventListener("click", () => {
  state.settings.config = {};
  delete state.settings.outlineGradient;
  delete state.settings.writingDurationMs;
  delete state.settings.goldEnabled;
  drawConfig();
  settingsChanged();
});
$("render").addEventListener("click", () => renderPreview(false));
$("frame").addEventListener("click", () => renderPreview(true));
$("preview-play").addEventListener("click", () => {
  if (!previewClip) renderPreview(false, true);
  else if (previewVideo.paused || previewVideo.ended) playPreview();
  else previewVideo.pause();
});
$("preview-fullscreen").addEventListener("click", async () => {
  try { await previewVideo.requestFullscreen(); }
  catch (error) { status("preview-status", "无法进入全屏 · " + error.message, true); }
});
document.addEventListener("fullscreenchange", () => {
  previewVideo.controls = document.fullscreenElement === previewVideo;
});
for (const event of ["loadedmetadata", "timeupdate", "seeked", "play", "pause", "ended"]) {
  previewVideo.addEventListener(event, syncPlayback);
}
$("scrub").addEventListener("input", () => {
  syncScrub();
  const time = Number($("scrub").value);
  if (previewClip && time >= previewClip.start && time < previewClip.end) {
    previewVideo.pause();
    previewVideo.currentTime = time - previewClip.start;
  } else {
    invalidateClip();
    scheduleFrame(180);
  }
});
for (const [id, label] of [["start", "开始"], ["end", "结束"]]) {
  $(id).addEventListener("input", invalidateClip);
  $("set-" + id).addEventListener("click", () => {
    $(id).value = seconds($("scrub").value);
    invalidateClip();
    status("preview-status", label + "时间已设为 " + $(id).value + " 秒");
  });
}
$("size").addEventListener("change", () => scheduleFrame(30));
$("export").addEventListener("click", async () => {
  $("export-panel").hidden = false;
  $("export").disabled = true;
  $("exports").replaceChildren();
  try {
    const result = await job("/api/export", {settings: settings()}, (message) => status("export-status", message));
    links("exports", result);
  } catch (error) {
    status("export-status", error.message, true);
  } finally {
    $("export").disabled = false;
  }
});
for (const id of ["search", "variant", "filter-status"]) $(id).addEventListener("input", drawLibrary);
$("board").addEventListener("click", (event) => {
  const box = $("board").getBoundingClientRect();
  const x = (event.clientX-box.left)*$("board").width/box.width;
  const y = (event.clientY-box.top)*$("board").height/box.height;
  const ctx = $("board").getContext("2d");
  const hit = [...hitTargets].reverse().find(({path}) => ctx.isPointInPath(path, x, y, "evenodd"));
  if (hit) pickUnit(hit.id);
});
$("group").addEventListener("click", groupSelected);
$("reverse").addEventListener("click", () => {
  for (const id of state.picked) {
    const {part, i} = locate(id);
    part[i] = -part[i];
  }
  edited();
});
for (const [id, step] of [["up-unit", -1], ["down-unit", 1]]) $(id).addEventListener("click", () => {
  const {part, i} = locate(state.picked[0]);
  if (move(part, i, step)) edited();
});
for (const [id, action] of [["lift", "lift"], ["route", "reroute"], ["connect", "merge"]]) {
  $(id).addEventListener("click", () => joinSelected(action));
}
$("clear").addEventListener("click", () => { state.picked = []; showDraft(); });
$("reset-glyph").addEventListener("click", () => {
  if (state.glyph) { state.draft = copy(state.glyph.ops); state.picked = []; edited(); }
});
$("save").addEventListener("click", saveGlyph);

function editableStyles() {
  return state.source.roles ? Object.keys(state.source.styles).filter((key) => state.source.roles[key] !== "static")
    : [];
}

const preparationLabels = {missing: "未入库", fetch_failed: "抓取失败", repair: "需要手修",
  no_reference: "无参考笔顺", provisional: "临时方案", auto: "自动通过", agent: "库中已有",
  noto: "黑体已拟合", noto_failed: "黑体拟合失败", manual: "已手修", svg: "SVG 已校验", svg_failed: "SVG 校验失败"};

function drawGlyphStatus(value) {
  $("glyph-status").dataset.status = value;
  $("glyph-status").textContent = preparationLabels[value] || value;
}

async function refreshLibrary() {
  state.library = await api("/api/library");
  drawLibrary();
  if (!projectId) return;
  if (state.source && Object.values(state.source.glyphSources.styles).concat(state.source.glyphSources.default).includes("noto")) {
    $("prepare-counts").textContent = "正在本地拟合 Noto 黑体，首次处理可能需要几分钟…";
    $("prepare-generate").disabled = true;
  }
  const entries = await api("/api/preparation");
  const pending = entries.filter((entry) => !entry.ready);
  $("preview-glyphs").replaceChildren();
  if (pending.length) {
    $("preview-glyphs").append("待处理字以静态字体预览 · " + [...new Set(pending.map((g) => g.char))].join("、") + " ",
      button("查看字形状态", () => tab("project")));
  }
  const corrected = entries.filter((entry) => entry.source === "noto" && entry.audit?.manual).length;
  $("prepare-counts").textContent = entries.length + " 个字形 · 待处理 " + pending.length +
    (corrected ? " · Noto 内置校正 " + corrected : "");
  $("prepare-fetch").disabled = !pending.some((entry) => ["missing", "fetch_failed"].includes(entry.status));
  $("prepare-generate").disabled = pending.length > 0;
  const visible = entries.filter((entry) => !entry.ready || entry.status === "provisional" || entry.projectGlyph);
  $("prepare-list").replaceChildren(...visible.map((entry) => {
    const label = entry.char + " · " + sourceLabel(entry.source) + " · " + variantLabels[entry.variant] +
      " · " + (preparationLabels[entry.status] || entry.status);
    const item = node("li", [label, ...entry.errors].join(" · "));
    if (entry.editable) item.append(button("打开字形", () => { tab("glyph"); openGlyph(entry); }));
    return item;
  }));
}

function sourceLabel(key) {
  return key === "gothic" ? "KAGE 黑体" : state.source.glyphSourceLabels[key];
}

function fillSources(select, value, inherit) {
  const source = state.source;
  const options = Object.keys(source.glyphSourceLabels).map((key) => new Option(sourceLabel(key), key));
  if (inherit) options.unshift(new Option("跟随工程默认 · " + sourceLabel(source.glyphSources.default), ""));
  select.replaceChildren(...options);
  select.value = value;
}

function drawProject() {
  const source = state.source;
  const project = source.project;
  $("project-options").hidden = !project;
  $("prepare-panel").hidden = !project;
  if (!project) return;
  $("project-name").textContent = project.name;
  fillSources($("glyph-source-default"), source.glyphSources.default, false);
  const counts = source.timingCounts;
  $("project-counts").textContent = source.events.length + " 条事件 · 对白 " + source.dialogueCount +
    " · 注释 " + (source.events.length - source.dialogueCount) + " · 有卡拉 OK 时间轴 " + (counts.karaoke || 0) +
    " · 按字均分时间 " + (counts.equal || 0);
  $("role-fields").replaceChildren(...Object.keys(source.styles).map((name) => {
    const row = node("div", undefined, "project-role");
    const count = source.events.filter((event) => event.style === name && event.kind === "dialogue").length;
    const label = node("label", name + " · " + count + " 条对白");
    const choice = node("select");
    choice.dataset.style = name;
    choice.setAttribute("aria-label", name + " 角色");
    choice.append(new Option("静态文本", "static"), new Option("中文歌词", "cn"), new Option("日文歌词", "jp"));
    choice.value = source.roles[name];
    label.htmlFor = choice.id = "role-" + Object.keys(source.styles).indexOf(name);
    const glyph = node("label", "动画字形来源", "field");
    const selector = node("select");
    selector.dataset.glyphStyle = name;
    selector.setAttribute("aria-label", name + " 字形来源");
    fillSources(selector, source.glyphSources.styles[name] || "", true);
    glyph.append(selector);
    row.append(label, choice, glyph);
    if (source.staticFonts[name]) row.append(node("p", "静态字体 · " + source.staticFonts[name], "muted static-family"));
    return row;
  }));
  $("project-video").value = project.videoOverride;
  $("project-video").placeholder = project.video || "指定本机视频路径";
  $("project-comments").checked = source.animateComments;
  $("project-warnings").replaceChildren(...[
    ...(!source.video ? ["此工程未关联视频，将用纯色背景预览。请在「源视频路径」选择文件并保存工程。"] : []),
    ...(!source.events.some((event) => event.row) ? ["没有启用逐笔书写的对白。请为含对白的样式指定中文或日文角色并保存工程。"] : []),
    ...source.events.flatMap((event) => (event.warnings || []).map((warning) =>
      event.start + " · " + event.style + " · " + warning + "，保留为静态事件")),
    ...Object.values(source.fontWarnings || {}),
  ].map((message) => node("li", message)));
}

function settingsChanged(rebuildGothic = false) {
  scheduleFrame();
  if (!projectId) return;
  clearTimeout(settingsChanged.timer);
  settingsChanged.timer = setTimeout(() => {
    const current = settings();
    settingsChanged.pending = (settingsChanged.pending || Promise.resolve()).then(async () => {
      if (mappingSaving) return;
      try {
        await api("/api/project", {settings: current});
        if (rebuildGothic) {
          await prepareCachedGlyphs();
          scheduleFrame(30);
        }
        status("project-status", "已保存样式与参数");
      } catch (error) {
        status("project-status", error.message, true);
      }
    });
  }, 450);
}

function switchProject(id) {
  location.search = id ? "?project=" + encodeURIComponent(id) : "";
}

$("project-select").addEventListener("change", () => switchProject($("project-select").value));
$("library-source").addEventListener("change", drawLibrary);
for (const picker of all("[data-video-picker]")) {
  picker.addEventListener("click", async () => {
    const input = $(picker.dataset.videoPicker);
    const message = picker.closest(".video-picker").querySelector("[role=status]");
    message.hidden = true;
    picker.disabled = true;
    picker.textContent = "正在选择…";
    try {
      if (state.videoPickerAvailable === false) throw new Error("请重启 Studio 服务后再使用文件选择器");
      const initial = input.value.trim() || state.source?.video || $("import-path").value.trim() ||
        $("import-directory").value.trim();
      const {path} = await api("/api/pick-video", {initial});
      if (path) {
        input.value = path;
        if (input.id === "project-video") status("project-status", "视频已选，请点击「保存工程」应用到预览。");
      }
    } catch (error) {
      message.textContent = error.message;
      message.hidden = false;
    } finally {
      picker.textContent = "选择文件";
      picker.disabled = false;
    }
  });
}
$("style-source").addEventListener("change", async (event) => {
  if (mappingSaving) return;
  mappingSaving = true;
  clearTimeout(settingsChanged.timer);
  const field = event.target;
  field.disabled = true;
  try {
    await settingsChanged.pending;
    const glyphSources = copy(state.source.glyphSources);
    if (field.value) glyphSources.styles[state.style] = field.value;
    else delete glyphSources.styles[state.style];
    await api("/api/project", {glyphSources, settings: settings(true)});
    await loadSource(true);
    await prepareCachedGlyphs();
    scheduleFrame(30);
  } catch (error) {
    status("preview-status", error.message, true);
  } finally {
    field.disabled = false;
    mappingSaving = false;
  }
});
$("import-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const submit = event.submitter;
  submit.disabled = true;
  const file = $("import-file").files[0];
  try {
    const body = {path: $("import-path").value.trim(), directory: $("import-directory").value.trim(),
      video: $("import-video").value.trim()};
    if (file) {
      if (file.size > 12 * 1024 * 1024) throw new Error("请选择 12 MiB 以内的 ASS 文件");
      body.name = file.name;
      body.ass = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result.split(",", 2)[1]);
        reader.onerror = () => reject(reader.error);
        reader.readAsDataURL(file);
      });
    }
    const project = await api("/api/import", body);
    switchProject(project.id);
  } catch (error) {
    status("import-status", error.message, true);
    submit.disabled = false;
  }
});

let mappingSaving = false;
$("project-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  mappingSaving = true;
  clearTimeout(settingsChanged.timer);
  event.submitter.disabled = true;
  try {
    await settingsChanged.pending;
    const roles = Object.fromEntries(all("#role-fields [data-style]").map((el) => [el.dataset.style, el.value]));
    const glyphSources = {default: $("glyph-source-default").value,
      styles: Object.fromEntries(all("[data-glyph-style]").filter((el) => el.value).map((el) => [el.dataset.glyphStyle, el.value]))};
    const current = settings();
    current.styles = Object.fromEntries(Object.entries(current.styles).filter(([key]) => roles[key] !== "static"));
    await api("/api/project", {roles, glyphSources, settings: current, animateComments: $("project-comments").checked,
      video: $("project-video").value.trim()});
    status("project-status", "工程已保存，正在准备字形…");
    await loadSource();
    await prepareCachedGlyphs();
    status("project-status", "工程已保存");
  } catch (error) {
    status("project-status", error.message, true);
  } finally {
    mappingSaving = false;
    event.submitter.disabled = false;
  }
});

async function prepareCachedGlyphs() {
  const {roles, glyphSources} = state.source;
  if (!Object.keys(roles).some((name) => roles[name] !== "static" &&
      (glyphSources.styles[name] || glyphSources.default) === "gothic")) return;
  await job("/api/fetch", {network: false, source: "gothic", settings: settings(true)}, (message) => {
    status("prepare-status", message);
    if (!$("style-page").hidden) status("preview-status", message);
  });
  await refreshLibrary();
}

$("prepare-fetch").addEventListener("click", async () => {
  $("prepare-fetch").disabled = true;
  try {
    await job("/api/fetch", {}, (message) => status("prepare-status", message));
    await refreshLibrary();
    status("prepare-status", "已更新工程字库");
  } catch (error) {
    $("prepare-fetch").disabled = false;
    status("prepare-status", error.message, true);
  }
});

$("prepare-generate").addEventListener("click", async () => {
  $("prepare-generate").disabled = true;
  try {
    const result = await job("/api/export", {settings: settings()}, (message) => status("prepare-status", message));
    links("prepare-exports", result);
    $("prepare-exports").append(button("去预览", () => { tab("style"); scheduleFrame(30); }));
  } catch (error) {
    status("prepare-status", error.message, true);
  } finally {
    $("prepare-generate").disabled = false;
  }
});

async function loadSource(preserveSelection = false) {
  const selected = state.selectedEvent;
  const previousStyle = state.style;
  const source = await api("/api/source");
  state.source = source;
  state.settings = {styles: {}, config: {}, ...(source.project?.settings || {})};
  state.style = preserveSelection ? previousStyle : editableStyles()[0];
  if (projectId) {
    const activeModes = editableStyles().map((name) => source.glyphSources.styles[name] || source.glyphSources.default);
    document.querySelector('[data-tab="glyph"]').hidden = activeModes.length > 0 && activeModes.every((mode) => ["animcjk", "noto"].includes(mode));
    $("library-source").hidden = !activeModes.includes("gothic");
    if ($("library-source").hidden) $("library-source").value = "";
  }
  state.glyph = null;
  ++glyphRequest;
  ++state.validating;
  $("mode").value = state.settings.mode || "source";
  $("compact").querySelector('[value="paired"]').hidden = !projectId || source.canLegacy !== false;
  $("compact").value = ["light", "fast", "paired"].includes(state.settings.compact)
    ? state.settings.compact : state.settings.compact === true ? "exact" : "off";
  $("source-name").textContent = source.project?.name || source.source;
  $("event-filter").replaceChildren(new Option("所有事件", ""), ...Object.keys(source.styles).map((key) => new Option(key, key)));
  $("screen-empty").textContent = source.video ? "正在准备源视频预览…" : "正在准备纯色背景预览…";
  $("burn-video").placeholder = source.video || "填写本机视频路径";
  $("burn-crf").value = source.burnDefaults.crf;
  $("burn-preset").replaceChildren(...source.burnDefaults.presets.map((name) => new Option(presetLabels[name], name)));
  $("burn-preset").value = source.burnDefaults.preset;
  const existingBurn = sessionStorage.getItem(burnStorageKey);
  if (existingBurn && !activeBurn) {
    burnProgress({state: "queued", message: "正在读取压制进度…"});
    followBurn(existingBurn).catch((error) => burnProgress({state: "failed", message: error.message}));
  }
  drawStyle();
  drawConfig();
  drawProject();
  const duration = source.videoDuration || source.events.reduce((end, event) => Math.max(end, event.toSec), 1);
  setScrubRange(0, duration);
  const preparing = refreshLibrary();
  state.preparing = preparing;
  const first = (preserveSelection && source.events.find((event) => selected && event.start === selected.start &&
    event.style === selected.style && event.text === selected.text)) ||
    source.events.find((event) => event.row) || source.events.find((event) => event.kind === "dialogue");
  if (first) {
    const time = Number($("scrub").value);
    pickEvent(first, Boolean(projectId && first.row && !preserveSelection), false, Boolean(selected));
    if (preserveSelection) syncScrub(time);
  }
  else drawEvents();
  try {
    await preparing;
  } finally {
    if (state.preparing === preparing) state.preparing = null;
  }
}

async function initialize() {
  const {projects, hasDefault, videoPicker} = await api("/api/projects");
  state.videoPickerAvailable = Boolean(videoPicker);
  $("project-select").replaceChildren(new Option("请选择工程", ""),
    ...projects.map(({id, name}) => new Option(name, id)));
  $("project-select").value = projectId;
  if (projectId || !hasDefault) tab("project");
  if (projectId || hasDefault) await loadSource();
  else all('[data-tab="style"], [data-tab="glyph"]').forEach((el) => { el.disabled = true; });
}

const themeKey = "handwrite-studio-theme";
let savedTheme;
try { savedTheme = localStorage.getItem(themeKey); } catch {}
document.documentElement.dataset.theme = savedTheme === "dark" ? "dark" : "light";
$("theme").value = document.documentElement.dataset.theme;
$("theme").addEventListener("change", () => {
  const theme = $("theme").value;
  document.documentElement.dataset.theme = theme;
  try { localStorage.setItem(themeKey, theme); } catch {}
  if (state.glyph) drawBoards();
});

initialize().catch((error) => {
  $("fatal").hidden = false;
  status("fatal", "无法读取工程 · " + error.message, true);
});
