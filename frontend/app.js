"use strict";

const $ = (id) => document.getElementById(id);
const config = window.APP_CONFIG;
const MAX_PANELS = 30;
const AUTO_FRAME_LIMIT = 12;
const languages = {
  en: "英文", ja: "日文", ko: "韓文", zh: "簡體中文", "zh-TW": "繁體中文",
  es: "西班牙文", fr: "法文", de: "德文",
};
const statuses = {pending: "待上傳", ready: "可編輯", recognized: "已辨識", translated: "已翻譯", failed: "處理失敗"};
let token, active, cursor, drag, mokuroVolume, mokuroSelection, ocrWatch, busy = false, dirty = false;
let comics = [];

function status(message, error = false) {
  $("status").textContent = message;
  $("status").classList.toggle("error", error);
}

async function action(callback) {
  if (busy) return;
  busy = true;
  const controls = [...document.querySelectorAll("button, input, select, textarea")]
    .filter((control) => !control.disabled);
  controls.forEach((control) => { control.disabled = true; });
  $("workspace").setAttribute("aria-busy", "true");
  status("處理中…");
  try {
    await callback();
    if ($("status").textContent === "處理中…") status("");
  } catch (error) {
    status(error.message === "Failed to fetch" ? "連線失敗，請確認網路與部署的網站網址。" : error.message, true);
  } finally {
    busy = false;
    controls.forEach((control) => { control.disabled = false; });
    $("panels").querySelectorAll("textarea").forEach((field) => { field.readOnly = false; });
    $("workspace").removeAttribute("aria-busy");
  }
}

async function api(path, method = "GET", body) {
  const response = await fetch(config.apiEndpoint + path, {
    method, headers: {Authorization: `Bearer ${token}`,
                      ...(body ? {"Content-Type": "application/json"} : {})},
    body: body ? JSON.stringify(body) : undefined,
  });
  const result = await response.json();
  if (response.status === 401) {
    clearSession();
    throw new Error("登入已過期，請重新登入。");
  }
  if (!response.ok) throw new Error(result.message || `API 回應 HTTP ${response.status}`);
  return result;
}

function clearSession() {
  stopOcrWatch();
  token = active = cursor = drag = undefined;
  dirty = false;
  comics = [];
  $("login").reset();
  $("login").hidden = false;
  $("workspace").hidden = $("editor").hidden = $("logout").hidden = true;
  $("image").removeAttribute("src");
  $("panels").replaceChildren();
  $("overlay").replaceChildren();
  $("library").replaceChildren();
  resetMokuroPicker();
  mokuroVolume = undefined;
  $("mokuro-volume").textContent = "尚未載入 Mokuro 檔";
}

function allowLeaving() {
  return !dirty || window.confirm("目前有未儲存的框選或原文。確定離開嗎？");
}

function comicPath(id = active.id) {
  return `/comics/${id}`;
}

function renderLibrary() {
  $("library").replaceChildren(...comics.map((comic) => {
    const row = document.createElement("li");
    const button = document.createElement("button");
    button.textContent = `${comic.name} · ${statuses[comic.status] || comic.status}`;
    if (comic.id === active?.id) button.setAttribute("aria-current", "true");
    button.onclick = () => {
      if (!busy && allowLeaving()) action(() => openComic(comic.id));
    };
    row.append(button);
    return row;
  }));
  $("more").hidden = !cursor;
}

async function loadLibrary(append = false) {
  const page = await api(append && cursor ? `/comics?cursor=${encodeURIComponent(cursor)}` : "/comics");
  comics = [...(append ? comics : []), ...page.comics]
    .sort((a, b) => b.createdAt.localeCompare(a.createdAt));
  cursor = page.cursor;
  renderLibrary();
}

async function openComic(id, preparedTranslation) {
  stopOcrWatch();
  active = await api(comicPath(id));
  dirty = false;
  resetMokuroPicker();
  if (active.sourceLanguage) $("source").value = active.sourceLanguage;
  $("editor").hidden = false;
  $("title").textContent = active.name;
  $("tools").hidden = !active.imageUrl;
  $("complete").hidden = Boolean(active.imageUrl);
  if (active.imageUrl) {
    $("image").src = active.imageUrl;
  } else {
    $("image").removeAttribute("src");
  }
  renderPanels();
  renderLibrary();
  if (active.ocrStatus === "queued") {
    status("Mokuro 正在背景辨識日文，可先瀏覽圖片。");
    watchMokuro(active.id, active.ocrQueuedAt, preparedTranslation);
    return;
  }
  if (active.ocrStatus === "failed") {
    status(active.ocrError || "Mokuro 辨識失敗。", true);
    return;
  }
  if (active.ocrStatus === "done" && preparedTranslation) {
    await finishAutomaticTranslation(preparedTranslation);
    return;
  }
  if (active.taskError) status(active.taskError, true);
  if (active.imageUrl && active.panels.length === 0 && $("auto-frame-on-load").checked) {
    if (mokuroVolume) await applyMokuroToCurrentPage();
    else status("已開啟圖片。載入 .mokuro 檔即可帶入框選和日文原文。");
  }
}

function drawBox(panel, index, draft = false) {
  const box = document.createElement("div");
  box.className = draft ? "box draft" : "box";
  Object.assign(box.style, {left: `${panel.x * 100}%`, top: `${panel.y * 100}%`,
                           width: `${panel.w * 100}%`, height: `${panel.h * 100}%`});
  if (!draft) {
    const label = document.createElement("span");
    label.textContent = index + 1;
    box.append(label);
  }
  return box;
}

function renderOverlay(draft) {
  const boxes = active.panels.map((panel, index) => drawBox(panel, index));
  if (draft) boxes.push(drawBox(draft, 0, true));
  $("overlay").replaceChildren(...boxes);
}

function panelButton(label, accessibleLabel, callback, disabled = false) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = label;
  button.setAttribute("aria-label", accessibleLabel);
  button.disabled = disabled;
  button.onclick = () => {
    if (busy) return;
    callback();
    dirty = true;
    renderPanels();
  };
  return button;
}

function renderPanels() {
  renderOverlay();
  $("panels").replaceChildren(...active.panels.map((panel, index) => {
    const row = document.createElement("li");
    row.className = "panel";
    row.id = `panel-${panel.id}`;
    const toolbar = document.createElement("div");
    toolbar.className = "toolbar";
    const caption = document.createElement("strong");
    caption.textContent = `第 ${index + 1} 格`;
    const move = (position) => {
      active.panels.splice(index, 1);
      active.panels.splice(position, 0, panel);
    };
    toolbar.append(caption,
      panelButton("↑", "往前移一格", () => move(index - 1), index === 0),
      panelButton("↓", "往後移一格", () => move(index + 1), index === active.panels.length - 1),
      panelButton("移除", "移除框選", () => active.panels.splice(index, 1)));
    const label = document.createElement("label");
    label.textContent = "原文";
    const original = document.createElement("textarea");
    original.rows = 2;
    original.value = panel.text || "";
    original.readOnly = busy;
    const translationLabel = document.createElement("label");
    const translationCaption = document.createElement("span");
    const translation = document.createElement("textarea");
    translation.rows = 2;
    translation.value = panel.translation || "";
    translation.readOnly = busy;
    const updateCaption = () => {
      translationCaption.textContent = panel.target ? `譯文（${languages[panel.target]}）` : "譯文";
    };
    updateCaption();
    translation.oninput = () => {
      panel.translation = translation.value;
      if (translation.value.trim()) panel.target = $("target").value;
      else delete panel.target;
      updateCaption();
      dirty = true;
    };
    original.oninput = () => {
      panel.text = original.value;
      panel.translation = "";
      delete panel.target;
      translation.value = "";
      updateCaption();
      dirty = true;
    };
    label.append(original);
    translationLabel.append(translationCaption, translation);
    row.append(toolbar, label, translationLabel);
    return row;
  }));
}

function point(event) {
  const bounds = $("overlay").getBoundingClientRect();
  const clamp = (value) => Math.max(0, Math.min(1, value));
  return {x: clamp((event.clientX - bounds.left) / bounds.width),
          y: clamp((event.clientY - bounds.top) / bounds.height)};
}

function rectangle(start, end) {
  return {x: Math.min(start.x, end.x), y: Math.min(start.y, end.y),
          w: Math.abs(start.x - end.x), h: Math.abs(start.y - end.y)};
}

async function savePanels() {
  if (!dirty) return;
  const data = await api(`${comicPath()}/panels`, "PATCH",
                         {revision: active.revision, panels: active.panels});
  applyUpdate(data);
  dirty = false;
}

function applyUpdate(data) {
  Object.assign(active, data);
  const listed = comics.find((comic) => comic.id === active.id);
  if (listed) listed.status = active.status;
  renderPanels();
  renderLibrary();
}

function stopOcrWatch() {
  if (!ocrWatch) return;
  clearTimeout(ocrWatch.timer);
  ocrWatch.prepared?.dispose();
  ocrWatch = undefined;
}

function prepareChromeTranslation(source, target) {
  if (!globalThis.Translator?.create || source === target) return undefined;
  const code = (language) => language === "zh-TW" ? "zh-Hant" : language;
  // Call create directly during the upload or Translate button gesture.
  const promise = globalThis.Translator.create({
    sourceLanguage: code(source),
    targetLanguage: code(target),
    monitor: (monitor) => {
      monitor.addEventListener("downloadprogress", (event) => {
        status(`正在下載 Chrome 翻譯語言包（${Math.round(event.loaded * 100)}%）…`);
      });
    },
  }).catch(() => null);
  return {promise, target, dispose: () => { void promise.then((model) => model?.destroy()); }};
}

async function translateCurrentPanels(translator, target) {
  const panels = active.panels.filter((panel) => panel.text?.trim());
  for (const [index, panel] of panels.entries()) {
    status(`翻譯中（${index + 1}/${panels.length}）…`);
    const translation = await translator.translate(panel.text);
    if (!translation.trim() || new TextEncoder().encode(translation).length > 8000) {
      throw new Error("Unexpected translation size");
    }
    panel.translation = translation;
    panel.target = target;
    dirty = true;
  }
}

async function finishAutomaticTranslation(prepared) {
  try {
    status("Mokuro 已框出日文。正在準備 Chrome 翻譯…");
    const translator = await prepared.promise;
    if (!translator) throw new Error("Chrome 語言包尚未就緒。請按「用 Chrome 依序翻譯」重試。");
    await translateCurrentPanels(translator, prepared.target);
    renderPanels();
    await savePanels();
    status("Mokuro 已完成框選，Chrome 譯文已儲存。");
  } catch (error) {
    if (active) renderPanels();
    status(error.message || "自動翻譯未完成。可手動校對或按翻譯重試。", true);
  }
}

function watchMokuro(id, queuedAt, prepared) {
  const watch = {id, token, prepared};
  ocrWatch = watch;
  const deadline = Math.max(Date.now() + 10_000, (Date.parse(queuedAt) || Date.now()) + 360_000);
  const tick = async () => {
    if (ocrWatch !== watch || token !== watch.token || active?.id !== id) return;
    if (Date.now() >= deadline) {
      stopOcrWatch();
      status("Mokuro 尚未回傳結果。可稍後重新開啟漫畫查看；若持續逾時，請檢查 OCR Lambda 日誌。", true);
      return;
    }
    if (!busy) {
      try {
        const data = await api(comicPath(id));
        if (ocrWatch !== watch || token !== watch.token || active?.id !== id) return;
        if (!busy && data.ocrStatus !== "queued") {
          // Detach without discarding the already-prepared translator.
          ocrWatch = undefined;
          if (dirty) {
            prepared?.dispose();
            status("OCR 已完成處理。請保留目前編輯內容，重新開啟漫畫即可查看雲端結果。", true);
            return;
          }
          applyUpdate(data);
          if (data.ocrStatus !== "done") {
            prepared?.dispose();
            if (data.ocrStatus === "failed") status(data.ocrError || "Mokuro 辨識失敗。", true);
            return;
          }
          if (!prepared) {
            status("Mokuro 已框出日文文字。可校對後按「用 Chrome 依序翻譯」。");
            return;
          }
          await action(async () => {
            try {
              await finishAutomaticTranslation(prepared);
            } finally {
              prepared.dispose();
            }
          });
          return;
        }
      } catch (error) {
        if (ocrWatch === watch) {
          stopOcrWatch();
          status(error.message, true);
        }
        return;
      }
    }
    if (ocrWatch === watch) watch.timer = setTimeout(tick, 3000);
  };
  watch.timer = setTimeout(tick, 1000);
}

function resetMokuroPicker() {
  mokuroSelection = undefined;
  $("mokuro-file").value = "";
  $("mokuro-picker").hidden = true;
  $("mokuro-page").replaceChildren();
}

function imageBasename(path) {
  return path.replaceAll("\\", "/").split("/").at(-1).normalize("NFC").toLowerCase();
}

function matchingMokuroPages(document, filename, width, height) {
  if (!Array.isArray(document?.pages) || document.pages.length === 0) {
    throw new Error("這份 .mokuro 檔沒有頁面。請用 Mokuro 匯出含 OCR 結果的 .mokuro 檔。");
  }
  const pages = document.pages.flatMap((page, index) => {
    if (typeof page?.img_path !== "string" || !page.img_path || !Array.isArray(page.blocks)
        || page.img_width !== width || page.img_height !== height) return [];
    return [{page, pageNumber: index + 1}];
  });
  if (!pages.length) {
    throw new Error(`找不到尺寸與目前圖片相同的 Mokuro 頁面（${width} × ${height}）。請使用原尺寸圖片。`);
  }
  const exact = pages.filter(({page}) => imageBasename(page.img_path) === imageBasename(filename));
  return {options: exact.length ? exact : pages, automatic: exact.length === 1};
}

function readMokuroPanels(page) {
  // Mokuro stores pixel coordinates [left, top, right, bottom] and ordered text lines.
  const normalizeAxis = (start, end, size) => {
    const limit = 1_000_000;
    const low = Math.round(Math.min(limit, Math.max(0, start / size * limit)));
    const high = Math.round(Math.min(limit, Math.max(0, end / size * limit)));
    if (high <= low) return null;
    const extent = Math.max(5000, high - low);
    const origin = Math.max(0, Math.min(limit - extent, Math.floor((low + high - extent) / 2)));
    return [origin / limit, extent / limit];
  };
  const panels = [];
  let skipped = 0;
  for (const block of page.blocks) {
    if (!Array.isArray(block?.box) || block.box.length !== 4 || !block.box.every(Number.isFinite)
        || !Array.isArray(block.lines) || !block.lines.every((line) => typeof line === "string")) {
      skipped += 1;
      continue;
    }
    const text = block.lines.join("\n").trim();
    const [left, top, right, bottom] = block.box;
    const horizontal = normalizeAxis(left, right, page.img_width);
    const vertical = normalizeAxis(top, bottom, page.img_height);
    if (!text || /[\uD800-\uDFFF]/u.test(text) || new TextEncoder().encode(text).length > 4000 || !horizontal || !vertical) {
      skipped += 1;
      continue;
    }
    const [x, w] = horizontal;
    const [y, h] = vertical;
    panels.push({id: crypto.randomUUID().replaceAll("-", ""), x, y, w, h, text});
  }
  if (panels.length === 0) throw new Error("選定的 Mokuro 頁面沒有可匯入的文字框。");
  if (panels.length > MAX_PANELS) {
    throw new Error(`選定頁面有 ${panels.length} 個文字框，超過工作台的 ${MAX_PANELS} 格上限。現有框選已保留。`);
  }
  return {panels, skipped};
}

async function importMokuroPage(entry) {
  const {page, pageNumber} = entry;
  const {panels, skipped} = readMokuroPanels(page);
  if ((active.panels.length || dirty) && !window.confirm(
    `將第 ${pageNumber} 頁「${page.img_path}」的 ${panels.length} 個框匯入「${active.name}」，並取代目前框選、原文及譯文？`
  )) {
    status("已取消匯入。");
    return;
  }
  const saved = await api(`${comicPath()}/panels`, "PATCH", {revision: active.revision, panels});
  applyUpdate(saved);
  dirty = false;
  $("source").value = "ja";
  resetMokuroPicker();
  const skippedNote = skipped ? ` 已略過 ${skipped} 個空白或無效的框。` : "";
  status(`已匯入並儲存第 ${pageNumber} 頁的 ${panels.length} 個日文文字框。${skippedNote}`);
}

$("mokuro-open").onclick = () => {
  if (!busy) $("mokuro-file").click();
};
$("apply-mokuro").onclick = () => {
  if (busy) return;
  if (!mokuroVolume) $("mokuro-file").click();
  else action(applyMokuroToCurrentPage);
};

async function applyMokuroToCurrentPage() {
  resetMokuroPicker();
  if (!active?.imageUrl || !mokuroVolume) return;
  const image = $("image");
  try {
    await image.decode();
  } catch {
    throw new Error("無法確認目前圖片的尺寸。請重新開啟漫畫後再匯入。");
  }
  const {options, automatic} = matchingMokuroPages(
    mokuroVolume, active.name, image.naturalWidth, image.naturalHeight,
  );
  if (automatic) return importMokuroPage(options[0]);
  mokuroSelection = {comicId: active.id, options};
  $("mokuro-page").replaceChildren(new Option("請選擇與目前圖片相符的頁面", ""),
    ...options.map(({page, pageNumber}, index) => new Option(`第 ${pageNumber} 頁 · ${page.img_path}`, String(index))));
  $("mokuro-picker").hidden = false;
  status("無法用檔名和尺寸唯一配對。請核對原檔路徑後選擇頁面。");
}

$("mokuro-file").onchange = (event) => {
  const file = event.currentTarget.files[0];
  if (!file) return;
  action(async () => {
    resetMokuroPicker();
    if (file.size > 25 * 1024 * 1024) throw new Error(".mokuro 檔案上限為 25 MiB。");
    let volumeData;
    try {
      volumeData = JSON.parse((await file.text()).replace(/^\uFEFF/, ""));
    } catch {
      throw new Error("無法讀取 .mokuro 檔案。請選擇 Mokuro 匯出的 JSON 格式 .mokuro 檔。");
    }
    if (!Array.isArray(volumeData?.pages) || !volumeData.pages.length) {
      throw new Error("這份 .mokuro 檔沒有頁面。請選擇含 OCR 結果的 .mokuro 檔。");
    }
    mokuroVolume = volumeData;
    $("mokuro-volume").textContent = `已載入 ${file.name}（${volumeData.pages.length} 頁）`;
    if (active?.imageUrl) await applyMokuroToCurrentPage();
    else status("Mokuro 檔已載入。上傳或開啟對應的漫畫頁即可套用。");
  });
};
$("mokuro-apply").onclick = () => action(async () => {
  const index = $("mokuro-page").value;
  const entry = index === "" ? undefined : mokuroSelection?.options[Number(index)];
  if (!entry || mokuroSelection.comicId !== active?.id) throw new Error("請選擇目前圖片對應的 Mokuro 頁面。");
  await importMokuroPage(entry);
});

const OCR_LANGUAGES = {
  ja: ["jpn", "jpn_vert"], zh: ["chi_sim", "chi_sim_vert"],
  "zh-TW": ["chi_tra", "chi_tra_vert"], ko: ["kor", "kor_vert"],
  en: ["eng"], es: ["spa"], fr: ["fra"], de: ["deu"],
};
const OCR_CDN = "https://cdn.jsdelivr.net/npm/tesseract.js@6.0.1";
const CJK_OCR = new Set(["ja", "zh", "zh-TW", "ko"]);
let ocrLibrary;

function loadOcrLibrary() {
  if (!ocrLibrary) {
    ocrLibrary = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = `${OCR_CDN}/dist/tesseract.min.js`;
      script.integrity = "sha384-r1ru3tcf6FhnCFR4B7pIFG+BhFF9LlFtz/P1y4pblWn3AGs9y3lBx5SKLNf4+rED";
      script.crossOrigin = "anonymous";
      const finish = (result) => {
        clearTimeout(timeout);
        if (result) resolve(result);
        else {
          script.remove();
          reject(new Error("無法下載瀏覽器 OCR。請確認網路，或手動框選並輸入原文。"));
        }
      };
      const timeout = setTimeout(() => finish(), 30_000);
      script.onload = () => finish(globalThis.Tesseract);
      script.onerror = () => finish();
      document.head.append(script);
    }).catch((error) => {
      ocrLibrary = undefined;
      throw error;
    });
  }
  return ocrLibrary;
}

async function ocrImage() {
  status("正在讀取圖片以辨識文字…");
  const load = (url) => fetch(url, {signal: AbortSignal.timeout(20_000)});
  const {imageUrl} = await api(comicPath());
  active.imageUrl = imageUrl;
  let response;
  try {
    response = await load(imageUrl);
  } catch {
    throw new Error("OCR 無法讀取私人圖片。請檢查網路及漫畫 Bucket 的 CORS 是否允許工作台網址。");
  }
  if (!response.ok) {
    const permission = response.status === 403 ? "請確認 Lambda 角色的 s3:GetObjectVersion 權限。" : "";
    throw new Error(`無法讀取 OCR 圖片（HTTP ${response.status}）。${permission}`);
  }
  const bitmap = await createImageBitmap(await response.blob());
  try {
    const scale = Math.min(2600 / Math.max(bitmap.width, bitmap.height), 2);
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(bitmap.width * scale));
    canvas.height = Math.max(1, Math.round(bitmap.height * scale));
    const context = canvas.getContext("2d", {alpha: false});
    context.fillStyle = "white";
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    return canvas;
  } finally {
    bitmap.close();
  }
}

function normalizedBox(bbox, canvas) {
  if (!bbox || ![bbox.x0, bbox.x1, bbox.y0, bbox.y1].every(Number.isFinite)) return null;
  const clamp = (value) => Math.max(0, Math.min(1, value));
  const units = (value) => Math.round(clamp(value) * 1_000_000);
  const pad = Math.max(3, Math.min(bbox.x1 - bbox.x0, bbox.y1 - bbox.y0) * .12);
  const x = units((bbox.x0 - pad) / canvas.width), y = units((bbox.y0 - pad) / canvas.height);
  const right = units((bbox.x1 + pad) / canvas.width), bottom = units((bbox.y1 + pad) / canvas.height);
  if (right - x < 5000 || bottom - y < 5000) return null;
  return {x: x / 1_000_000, y: y / 1_000_000, w: (right - x) / 1_000_000, h: (bottom - y) / 1_000_000};
}

function cleanOcrText(text, source) {
  const cleaned = (text || "").trim();
  if (source === "ja" && !/[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]/u.test(cleaned)) return "";
  if ((source === "zh" || source === "zh-TW") && !/\p{Script=Han}/u.test(cleaned)) return "";
  if (source === "ko" && !/[\p{Script=Hangul}\p{Script=Han}]/u.test(cleaned)) return "";
  if (!/[\p{L}\p{N}]/u.test(cleaned)) return "";
  const lines = CJK_OCR.has(source) ? cleaned.replace(/[ \t]+/g, "") : cleaned;
  return [...lines].slice(0, 1000).join("");
}

function panelCandidates(data, canvas, source, vertical) {
  return (data.blocks || []).flatMap((block) => (block.paragraphs || []).flatMap((paragraph) => {
    const box = normalizedBox(paragraph.bbox, canvas);
    const regions = box && box.w * box.h > .35 ? (paragraph.lines || []) : [paragraph];
    return regions.flatMap((region) => {
      const bounds = normalizedBox(region.bbox, canvas);
      const confidence = region.confidence ?? data.confidence ?? 0;
      const text = cleanOcrText(region.text, source);
      const length = [...text.replace(/\s/g, "")].length;
      if (!bounds || !length || confidence < (length >= 5 ? 24 : 38)) return [];
      const aligned = vertical ? bounds.h > bounds.w * 1.6 : bounds.w > bounds.h * 1.6;
      const score = confidence + (aligned ? 8 : 0) + Math.min(20, length * 2);
      return [{...bounds, text, score}];
    });
  }));
}

function deduplicatePanels(candidates, source) {
  const selected = [];
  for (const region of [...candidates].sort((a, b) => b.score - a.score)) {
    const duplicate = selected.some((other) => {
      const width = Math.max(0, Math.min(region.x + region.w, other.x + other.w) - Math.max(region.x, other.x));
      const height = Math.max(0, Math.min(region.y + region.h, other.y + other.h) - Math.max(region.y, other.y));
      return width * height >= .72 * Math.min(region.w * region.h, other.w * other.h);
    });
    if (!duplicate) selected.push(region);
  }
  const rows = [];
  for (const region of selected.sort((a, b) => a.y - b.y)) {
    const row = rows.find(([first]) => region.y - first.y <= Math.min(first.h, region.h) * .45);
    if (row) row.push(region);
    else rows.push([region]);
  }
  return rows.flatMap((row) => row.sort((a, b) => source === "ja" ? b.x - a.x : a.x - b.x));
}

function cropForOcr(canvas, panel) {
  const x = Math.floor(panel.x * canvas.width), y = Math.floor(panel.y * canvas.height);
  const w = Math.min(canvas.width - x, Math.ceil(panel.w * canvas.width));
  const h = Math.min(canvas.height - y, Math.ceil(panel.h * canvas.height));
  const scale = Math.min(2, 1400 / Math.max(w, h));
  const crop = document.createElement("canvas");
  crop.width = Math.max(1, Math.round(w * scale)) + 24;
  crop.height = Math.max(1, Math.round(h * scale)) + 24;
  const context = crop.getContext("2d", {alpha: false});
  context.fillStyle = "white";
  context.fillRect(0, 0, crop.width, crop.height);
  context.drawImage(canvas, x, y, w, h, 12, 12, crop.width - 24, crop.height - 24);
  return crop;
}

async function scanPage(source, panels = []) {
  const canvas = await ocrImage();
  const library = await loadOcrLibrary();
  const candidates = [], results = new Map();
  for (const [index, model] of OCR_LANGUAGES[source].entries()) {
    const vertical = index > 0;
    const layout = vertical ? "直排" : "橫排";
    status(`正在準備${layout} OCR 語言包…`);
    let rejectWorker;
    const workerError = new Promise((_, reject) => { rejectWorker = reject; });
    let worker;
    let abandoned = false;
    const timeout = setTimeout(() => {
      rejectWorker(new Error("OCR 逾時"));
    }, 120_000);
    try {
      const startup = library.createWorker(model, 1, {
        workerPath: `${OCR_CDN}/dist/worker.min.js`,
        corePath: "https://cdn.jsdelivr.net/npm/tesseract.js-core@6.0.0",
        langPath: "https://tessdata.projectnaptha.com/4.0.0_fast",
        errorHandler: rejectWorker,
      }).then(async (loaded) => {
        if (abandoned) await loaded.terminate();
        return loaded;
      });
      worker = await Promise.race([startup, workerError]);
      const pageMode = panels.length ? (vertical ? "5" : "6") : (vertical ? "3" : "11");
      await Promise.race([worker.setParameters({tessedit_pageseg_mode: pageMode}), workerError]);
      if (!panels.length) {
        status(`正在掃描${layout}文字區域…`);
        const {data} = await Promise.race([worker.recognize(canvas, {}, {blocks: true}), workerError]);
        candidates.push(...panelCandidates(data, canvas, source, vertical));
      } else {
        for (const [position, panel] of panels.entries()) {
          status(`正在辨識${layout}文字（${position + 1}/${panels.length}）…`);
          const {data} = await Promise.race([worker.recognize(cropForOcr(canvas, panel)), workerError]);
          const text = cleanOcrText(data.text, source);
          const score = data.confidence ?? 0;
          if (text && score >= 30 && score > (results.get(panel.id)?.score ?? -1)) {
            results.set(panel.id, {text, score});
          }
        }
      }
    } catch {
      throw new Error(`${layout} OCR 無法完成。請確認語言包可下載，或縮小圖片後重試。現有框選可繼續手動編輯。`);
    } finally {
      clearTimeout(timeout);
      abandoned = true;
      if (worker) await worker.terminate();
    }
  }
  return {candidates: deduplicatePanels(candidates, source), results};
}

async function autoFrame() {
  const {candidates} = await scanPage($("source").value);
  if (!candidates.length) {
    status("沒有找到足夠清楚的文字區域。可拖曳框選對白後按「辨識文字」。", true);
    return;
  }
  active.panels = candidates.slice(0, AUTO_FRAME_LIMIT).map(({score, ...panel}) => ({
    ...panel, id: crypto.randomUUID().replaceAll("-", ""),
  }));
  dirty = true;
  renderPanels();
  await savePanels();
  const extra = candidates.length > AUTO_FRAME_LIMIT ? `已保留閱讀順序前 ${AUTO_FRAME_LIMIT} 格。` : "";
  status(`已框選並儲存 ${active.panels.length} 個文字區域。${extra} 請先校對文字和順序。`);
}

$("login").onsubmit = (event) => {
  event.preventDefault();
  const form = new FormData(event.currentTarget);
  event.currentTarget.elements.password.value = "";
  if (!config) return status("缺少網站設定，請先執行前端部署腳本。", true);
  action(async () => {
    const response = await fetch(`https://cognito-idp.${config.region}.amazonaws.com/`, {
      method: "POST",
      headers: {"Content-Type": "application/x-amz-json-1.1",
                "X-Amz-Target": "AWSCognitoIdentityProviderService.InitiateAuth"},
      body: JSON.stringify({AuthFlow: "USER_PASSWORD_AUTH", ClientId: config.userPoolClientId,
                            AuthParameters: {USERNAME: form.get("email").trim(), PASSWORD: form.get("password")}}),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.message || "Cognito 登入失敗。");
    if (!data.AuthenticationResult?.IdToken) {
      throw new Error(`Cognito 要求額外驗證（${data.ChallengeName || "未知"}）。請使用腳本設定了永久密碼的展示帳號。`);
    }
    token = data.AuthenticationResult.IdToken;
    $("login").hidden = true;
    $("workspace").hidden = $("logout").hidden = false;
    await loadLibrary();
  });
};

$("logout").onclick = () => {
  if (allowLeaving()) {
    clearSession();
    status("已登出。");
  }
};
$("more").onclick = () => action(() => loadLibrary(true));
$("upload").onsubmit = (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const file = form.elements.image.files[0];
  if (!file || !allowLeaving()) return;
  action(async () => {
    const sourceLanguage = $("source").value;
    const prepared = config.mokuroCloudEnabled && sourceLanguage === "ja" && $("cloud-auto-translate").checked
      ? prepareChromeTranslation(sourceLanguage, $("target").value)
      : undefined;
    try {
      const {id, upload} = await api("/uploads", "POST",
                                     {name: file.name, contentType: file.type, size: file.size, sourceLanguage});
      const body = new FormData();
      for (const [name, value] of Object.entries(upload.fields)) body.append(name, value);
      body.append("file", file);
      const result = await fetch(upload.url, {method: "POST", body});
      if (result.status === 403) {
        throw new Error("S3 拒絕上傳。請檢查既有 Lambda 角色的 s3:PutObject、Bucket policy 與簽名效期。");
      }
      if (!result.ok) throw new Error(`圖片上傳失敗（HTTP ${result.status}）。`);
      await api(`${comicPath(id)}/complete`, "POST");
      form.reset();
      await loadLibrary();
      await openComic(id, prepared);
    } finally {
      if (ocrWatch?.prepared !== prepared) prepared?.dispose();
    }
  });
};

$("complete").onclick = () => action(async () => {
  const id = active.id;
  await api(`${comicPath(id)}/complete`, "POST");
  await loadLibrary();
  await openComic(id);
});
$("remove-comic").onclick = () => {
  if (!window.confirm(`確定要移除「${active.name}」嗎？`)) return;
  action(async () => {
    await api(comicPath(), "DELETE");
    stopOcrWatch();
    active = undefined;
    dirty = false;
    resetMokuroPicker();
    $("editor").hidden = true;
    $("image").removeAttribute("src");
    await loadLibrary();
    status("已移除漫畫。");
  });
};
$("save").onclick = () => action(async () => {
  await savePanels();
  status("已儲存框選、閱讀順序、原文和譯文。");
});
$("recognize").onclick = () => action(async () => {
  if (!active.panels.length) throw new Error("請先用 Mokuro 框選、手動框選，或選用 Tesseract 快速框選。");
  const overwrite = active.panels.some((panel) => panel.text || panel.translation);
  if (overwrite && !window.confirm("重新辨識可能更新原文並清除相應譯文。確定繼續嗎？")) return;
  if (CJK_OCR.has($("source").value)) {
    const {results} = await scanPage($("source").value, active.panels);
    if (!results.size) {
      status("框選內沒有辨識到足夠清楚的文字。可縮小框選或手動輸入原文。", true);
      return;
    }
    for (const panel of active.panels) {
      const text = results.get(panel.id)?.text;
      if (text && text !== panel.text) {
        panel.text = text;
        panel.translation = "";
        delete panel.target;
      }
    }
    dirty = true;
    renderPanels();
    await savePanels();
    status(`已辨識 ${results.size}/${active.panels.length} 格。請校對原文後再翻譯。`);
    return;
  }
  await savePanels();
  applyUpdate(await api(`${comicPath()}/recognize`, "POST"));
  status(active.panels.some((panel) => panel.text) ? "辨識完成。可校對原文後翻譯。" : "沒有辨識到框內文字。可直接輸入原文。");
});
$("auto-ocr").onclick = () => action(async () => {
  if (active.panels.length
      && !window.confirm("重新自動框選成功後會取代現有框選、原文和譯文。確定繼續嗎？")) return;
  await autoFrame();
});
$("translate").onclick = () => action(async () => {
  const source = $("source").value, target = $("target").value;
  if (source === target) throw new Error("原文與譯文語言必須不同。");
  const panels = active.panels.filter((panel) => panel.text?.trim());
  if (!panels.length) throw new Error("請先辨識圖片或填寫原文。");
  if (!globalThis.Translator?.create) {
    throw new Error("這個瀏覽器無法使用內建翻譯。請使用支援的桌面版 Chrome，或手動輸入譯文。");
  }
  if (panels.some((panel) => panel.translation)
      && !window.confirm("自動翻譯會覆蓋這些格子現有的譯文。確定繼續嗎？")) return;

  const prepared = prepareChromeTranslation(source, target);
  try {
    status("正在準備 Chrome 翻譯…");
    const translator = await prepared.promise;
    if (!translator) throw new Error("Chrome 翻譯語言包不可用");
    await translateCurrentPanels(translator, target);
  } catch (error) {
    renderPanels();
    throw new Error("Chrome 未能完成翻譯。請確認語言包可下載且支援此語言組合。已產生的譯文可繼續編輯，或手動補齊後儲存。");
  } finally {
    prepared.dispose();
  }
  renderPanels();
  await savePanels();
  status("已完成並儲存翻譯。");
});

for (const id of ["source", "target"]) {
  for (const [code, label] of Object.entries(languages)) $(id).add(new Option(label, code));
}
$("source").value = "ja";
$("target").value = "zh-TW";
$("cloud-translate-option").hidden = !config?.mokuroCloudEnabled;
$("image").onerror = () => {
  if (active?.imageUrl) status("圖片無法讀取。請重新開啟漫畫更新簽名網址，並檢查 s3:GetObjectVersion。", true);
};
const overlay = $("overlay");
overlay.onpointerdown = (event) => {
  if (busy || drag || event.button !== 0 || !$("image").naturalWidth) return;
  if (active.panels.length >= MAX_PANELS) return status(`每頁最多可框選 ${MAX_PANELS} 格。`, true);
  drag = {pointerId: event.pointerId, start: point(event)};
  overlay.setPointerCapture(event.pointerId);
};
overlay.onpointermove = (event) => {
  if (drag?.pointerId === event.pointerId) renderOverlay(rectangle(drag.start, point(event)));
};
overlay.onpointerup = (event) => {
  if (drag?.pointerId !== event.pointerId) return;
  const end = point(event);
  const panel = rectangle(drag.start, end);
  drag = undefined;
  if (!busy && panel.w >= .005 && panel.h >= .005) {
    active.panels.push({...panel, id: crypto.randomUUID().replaceAll("-", ""), text: ""});
    dirty = true;
  } else if (!busy && panel.w < .005 && panel.h < .005) {
    const hit = active.panels.findLast((box) =>
      end.x >= box.x && end.x <= box.x + box.w && end.y >= box.y && end.y <= box.y + box.h);
    const row = hit && $(`panel-${hit.id}`);
    if (row) {
      row.scrollIntoView({block: "nearest"});
      row.querySelector("textarea")?.focus({preventScroll: true});
    }
    renderOverlay();
    return;
  }
  renderPanels();
};
overlay.onlostpointercapture = () => {
  if (drag) {
    drag = undefined;
    renderOverlay();
  }
};
window.addEventListener("beforeunload", (event) => {
  if (dirty) {
    event.preventDefault();
    event.returnValue = "";
  }
});
