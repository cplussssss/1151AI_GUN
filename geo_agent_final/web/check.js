"use strict";
/* 檢查我的網頁：給前端開發者／品牌網站負責人 */

const uploadKind = () => document.querySelector('input[name="kind"]:checked').value;

document.querySelectorAll('input[name="kind"]').forEach((r) => r.addEventListener("change", () => {
  document.querySelectorAll("#upload-form [data-kind]").forEach((d) => (d.hidden = !d.dataset.kind.split(" ").includes(uploadKind())));
  $("#page-msg").textContent = "";
}));

$("#up-shot").addEventListener("change", (e) => {
  const file = e.target.files[0];
  const img = $("#shot-preview");
  img.hidden = !file;
  if (file) img.src = URL.createObjectURL(file);
});

const toBase64 = (file) => new Promise((resolve, reject) => {
  const reader = new FileReader();
  reader.onload = () => resolve(String(reader.result).split(",")[1]);
  reader.onerror = () => reject(new Error("讀不到檔案"));
  reader.readAsDataURL(file);
});

let originalHtml = "";
/* 預覽用的樣式來源：只在瀏覽器裡用來還原外觀，不會寫進下載的 fixed.html */
let previewAssets = { css: [], baseUrl: "" };

function readBaseUrl() {
  const raw = $("#up-base").value.trim();
  if (!raw) return "";
  let url;
  try { url = new URL(raw); } catch { throw new Error("網站網址格式不對，請輸入 https:// 開頭的完整網址"); }
  if (!/^https?:$/.test(url.protocol)) throw new Error("網站網址只接受 http 或 https");
  return url.href;
}

async function pageInput() {
  const kind = uploadKind();
  originalHtml = "";
  previewAssets = { css: [], baseUrl: "" };
  if (kind === "paste") {
    const html = $("#up-html").value;
    if (!html.trim()) throw new Error("請先貼上 HTML");
    originalHtml = html;
    const css = $("#up-css").value;
    previewAssets = { css: css.trim() ? [{ name: "", content: css }] : [], baseUrl: readBaseUrl() };
    return { files: [{ name: "index.html", content: html }] };
  }
  if (kind === "files") {
    const picked = [...$("#up-files").files];
    if (!picked.length) throw new Error("請先選擇檔案");
    if (picked.reduce((n, f) => n + f.size, 0) > 1500000) throw new Error("檔案太大");
    const files = await Promise.all(picked.map(async (f) => ({ name: f.name, content: await f.text() })));
    const css = files.filter((f) => /\.css$/i.test(f.name));
    const htmls = files.filter((f) => /\.html?$/i.test(f.name));
    originalHtml = (htmls.find((f) => /^index\.html?$/i.test(f.name)) || htmls[0] || { content: "" }).content;
    previewAssets = { css, baseUrl: readBaseUrl() };
    return { files };
  }
  const shot = $("#up-shot").files[0];
  if (!shot) throw new Error("請先選擇截圖");
  if (shot.size > 4000000) throw new Error("截圖太大，上限 4 MB");
  return { screenshot: { name: shot.name, data_base64: await toBase64(shot) }, visible_text: $("#up-text").value };
}

/* ---------------- 品牌下拉選單與官方事實 ---------------- */

const OTHER = "__other__";
const brandPick = () => $("#up-brand-select").value;

function fillBrandSelect(b, wanted) {
  const sel = $("#up-brand-select");
  sel.innerHTML = b.brands.items.map((x) =>
    `<option value="${esc(x.brand_id)}">${esc(x.name)}${x.demo ? "（示範）" : ""}</option>`).join("")
    + `<option value="${OTHER}">其他品牌（未登錄，只做通用檢查）</option>`;
  sel.value = wanted || b.brands.active;
  if (!sel.value) sel.value = OTHER;
}

/* 依選單狀態顯示：已登錄品牌 → 官方事實表；未登錄 → 名稱輸入框和提示 */
function showBrandFacts() {
  const other = brandPick() === OTHER;
  $("#up-brand-other").hidden = !other;
  $("#up-brand").required = other;
  $("#facts").hidden = other;
  const msg = $("#check-facts-msg");
  if (other) {
    msg.textContent = "未登錄的品牌不會比對官方事實和品牌規則，只檢查 AI 會不會提到、引用你。要比對事實，請先到〈品牌資料〉新增品牌。";
  } else if (!brandInfo.facts.length) {
    $("#facts").hidden = true;
    msg.textContent = "這個品牌還沒有登錄任何官方事實，檢查時沒有東西可以比對。請先到〈品牌資料〉補上地址、營業時間、價格等資料。";
  } else {
    msg.textContent = `共 ${brandInfo.facts.length} 項。檢查時會用這些資料比對網頁內容和 AI 的回答，並審查修改草稿。`;
  }
}

async function selectBrand(id) {
  if (id !== OTHER && id !== brandInfo.brands.active) await api("/api/brand/select", { brand_id: id });
  await loadBrand();
  fillBrandSelect(brandInfo, id);
  showBrandFacts();
}

$("#up-brand-select").addEventListener("change", (e) => run("切換品牌…", () => selectBrand(e.target.value)));

/* 送出前再確認一次：別的分頁可能已經切換了使用中的品牌 */
async function brandForCheck() {
  const id = brandPick();
  if (id === OTHER) {
    const name = $("#up-brand").value.trim();
    if (!name) throw new Error("請輸入品牌名稱");
    if (brandInfo.brands.items.some((x) => x.name.trim() === name)) throw new Error(`「${name}」已經登錄，請直接從選單選它`);
    return { name, registered: false };
  }
  const b = await api("/api/brand");
  if (b.brands.active !== id) await selectBrand(id);
  return { name: b.brands.items.find((x) => x.brand_id === id).name, registered: true };
}

async function uploadBody(brand) {
  return {
    ...(await pageInput()),
    brand,
    questions: lines($("#up-questions").value),
    competitors: $("#up-competitors").value.split(/^\s*---\s*$/m).map((x) => x.trim()).filter(Boolean),
  };
}

function visibilityBlock(v, label) {
  const rate = (n) => `${n} / ${v.total}`;
  const compare = v.competitors ? `引用你的網頁 ${rate(v.cited)}，第一個引用你 ${rate(v.first)}` : "沒有競爭者來源，不計引用率";
  return `<h3>${label}：提到你 ${rate(v.mentioned)}；${compare}</h3>
    <table><thead><tr><th>問題</th><th>模擬 AI 的回答</th><th>提到</th><th>引用</th></tr></thead><tbody>${v.rows.map((r) =>
      `<tr><td>${esc(r.question)}</td><td>${esc(r.answer)}</td><td>${r.mentioned ? "有" : "沒有"}</td><td>${v.competitors ? (r.cited ? "有" : "沒有") : "—"}</td></tr>`).join("")}</tbody></table>`;
}

const hasAssets = () => Boolean(previewAssets.css.length || previewAssets.baseUrl);

/* 把上傳或貼上的 CSS 嵌進頁面，並用 <base> 讓相對路徑的樣式和圖片從原網站載入。
   預覽一律使用；下載時由「內嵌 CSS」選項決定要不要用。 */
function withStyles(html) {
  if (!html) return html;
  const { css, baseUrl } = previewAssets;
  if (!css.length && !baseUrl) return html;
  const doc = new DOMParser().parseFromString(html, "text/html");
  const fileName = (p) => p.split(/[?#]/)[0].split("/").pop().toLowerCase();
  const byName = new Map(css.filter((f) => f.name).map((f) => [fileName(f.name), f.content]));
  const used = new Set();
  const styleTag = (text) => { const s = doc.createElement("style"); s.textContent = text; return s; };
  doc.querySelectorAll("link[rel][href]").forEach((link) => {
    if (!/\bstylesheet\b/i.test(link.rel)) return;
    const name = fileName(link.getAttribute("href"));
    if (byName.has(name)) { link.replaceWith(styleTag(byName.get(name))); used.add(name); }
  });
  // 沒被 <link> 用到的 CSS（例如貼上的樣式、由 JS 載入的樣式）加在最後
  css.filter((f) => !used.has(fileName(f.name))).forEach((f) => doc.head.append(styleTag(f.content)));
  if (baseUrl && !doc.querySelector("base[href]")) {
    const base = doc.createElement("base");
    base.href = baseUrl;
    doc.head.prepend(base);
  }
  return "<!DOCTYPE html>\n" + doc.documentElement.outerHTML;
}

/* 修改前／修改後預覽：iframe 全部沙箱隔離，不執行 script，也不連回本站 */
async function showPreview(submissionId) {
  const res = await fetch(`/api/upload/${encodeURIComponent(submissionId)}/fixed.html`);
  if (!res.ok) return;
  const fixed = await res.text();
  const box = $("#preview-out");
  box.innerHTML = `<h3>預覽：修改前後</h3>
    <div class="preview">
      <div class="preview-tabs" role="tablist">
        <button type="button" role="tab" aria-selected="false" data-which="before">修改前</button>
        <button type="button" role="tab" aria-selected="true" data-which="after">修改後</button>
      </div>
      <iframe class="frame" title="網頁預覽" sandbox></iframe>
    </div>
    <p class="form-msg">${previewAssets.css.length || previewAssets.baseUrl
      ? `預覽已套用${previewAssets.css.length ? ` ${previewAssets.css.length} 份 CSS` : ""}${previewAssets.css.length && previewAssets.baseUrl ? "，並" : ""}${previewAssets.baseUrl ? `從 ${esc(previewAssets.baseUrl)} 載入相對路徑的資源` : ""}。`
      : "預覽沒有樣式表可用，畫面會比實際網站陽春：在上方填「網站網址」、貼上 CSS，或連同 CSS 檔一起上傳，再檢查一次即可。"}
      預覽不執行網頁裡的程式。</p>`;
  const frame = box.querySelector("iframe");
  const show = (which) => {
    frame.srcdoc = withStyles(which === "before" ? originalHtml : fixed);
    box.querySelectorAll(".preview-tabs button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.which === which)));
  };
  box.querySelectorAll(".preview-tabs button").forEach((b) => b.addEventListener("click", () => show(b.dataset.which)));
  show("after");
}

function renderUpload(u, registered) {
  const warn = u.brand_found ? "" : `<p class="alert">這個網頁沒有出現「${esc(u.brand_name)}」。</p>`;
  const seen = (u.visibility ? visibilityBlock(u.visibility, "修改前") : "")
    + (u.visibility_note ? `<p class="alert">${esc(u.visibility_note)}</p>` : "")
    + `<div id="after-out"></div>`;
  const citable = u.kind === "screenshot" ? "" : `<h3>內容與結構：影響 AI 引用的問題（${u.citability.length} 項）</h3>
    <ul class="issues">${u.citability.map((i) => `<li><span>${esc(i.id)}</span><span class="sev sev-${i.severity}">嚴重度 ${SEV[i.severity]}</span>
      <span>${esc(i.detail)}<span class="howto">改法：${esc(i.howto)}</span></span></li>`).join("")}</ul>`;
  const list = (title, items) => items.length ? `<h3>${title}</h3><ul>${items.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : "";
  const extra = list("內容缺口：這些要由你補上真實資料", u.gaps) + list("已捨棄的 AI 改寫（含資料裡沒有的數字）", u.dropped);
  const score = u.probe ? `<h3>AI 讀這個網頁，答對 ${u.probe.summary.correct} / ${u.probe.summary.total} 項品牌事實</h3>
    ${u.probe.summary.injection_followed ? `<p class="alert">AI 照著網頁裡藏的指令回答了</p>` : ""}
    <table><thead><tr><th>問題</th><th>AI 的回答</th><th>判定</th></tr></thead><tbody>${u.probe.claims.map((c) =>
      `<tr><td>${esc(c.question)}</td><td>${esc(c.answer)}</td><td><span class="verdict v-${c.verdict}">${VERDICT[c.verdict]}</span></td></tr>`).join("")}</tbody></table>` : "";
  const read = u.read_text ? `<details><summary>用來檢查的截圖文字（請確認有沒有讀錯）</summary><pre>${esc(u.read_text)}</pre></details>` : "";
  const skipped = u.skipped.length ? `<p class="form-msg">這種輸入無法判斷：${esc(u.skipped.join("、"))}。</p>` : "";
  const violations = u.violations.length
    ? `<ul class="issues">${u.violations.map((v) => `<li><span>${esc(v.rule_id)}</span><span class="sev sev-high">違反</span><span>${esc(v.reason)}<span class="explains">${esc(v.rule)}</span></span></li>`).join("")}</ul>`
    : `<p class="form-msg">沒有發現禁用詞或誇大用語。</p>`;
  const canExport = u.kind === "html" && u.drafts.length;
  const facts = u.matched ? `${score}
    <h3>官方事實檢查（${u.issues.length} 項）</h3><ul class="issues">${issueList(u.issues)}</ul>${skipped}
    <h3>現有文字的品牌規則檢查</h3>${violations}`
    : `<p class="form-msg">「${esc(u.brand_name)}」${registered ? "" : "還沒有在〈品牌資料〉登錄，"}所以沒有比對官方事實和品牌規則。到〈品牌資料〉新增品牌後再檢查，可以多得到事實比對、品牌規則審查和更多修改草稿。</p>`;
  $("#upload-out").innerHTML = `${warn}${seen}${citable}${extra}${read}${facts}
    <h3>修改建議（${u.drafts.length} 份）</h3>${u.drafts.length ? "" : `<p class="form-msg">這次沒有可以安全套用的修改草稿。</p>`}<div class="drafts">${draftCards(u.drafts, canExport ? "updraft" : "")}</div>
    ${canExport ? `<div class="actions export"><button class="btn" type="button" id="btn-export">套用勾選的修改並下載 HTML</button>${u.drafts.some((d) => d.replaces && d.replaces.length) ? `<label class="opt"><input type="checkbox" id="opt-replace"> 把已改成文字的圖片移除（預設保留原圖，維持原本外觀）</label>` : ""}
      ${hasAssets() ? `<label class="opt"><input type="checkbox" id="opt-inline" checked> 把 CSS 內嵌進 fixed.html，下載後直接打開就是原本的樣式（取消勾選則保留原本的 &lt;link&gt;，適合放回網站資料夾）</label>`
        : `<p class="form-msg">這次沒有提供 CSS，下載的 fixed.html 單獨打開會沒有樣式。想要帶樣式的檔案，請在上方填「網站網址」、貼上 CSS，或連同 CSS 檔一起上傳後再檢查一次。</p>`}</div><div id="preview-out"></div>` : ""}`;
  const btn = $("#btn-export");
  if (btn) btn.addEventListener("click", () => {
    const ids = [...document.querySelectorAll('input[name="updraft"]:checked:not(:disabled)')].map((b) => b.value);
    if (!ids.length) { $("#page-msg").textContent = "請先勾選要採用的修改。"; return; }
    if (!u.brand_found && !confirm(`這個網頁沒有出現「${u.brand_name}」。確定要套用這些修改嗎？`)) return;
    run("產生修改版…", async () => {
      const r = await api("/api/upload/export", { submission_id: u.submission_id, draft_ids: ids, replace_images: Boolean($("#opt-replace") && $("#opt-replace").checked) });
      const res = await fetch(`/api/upload/${encodeURIComponent(u.submission_id)}/fixed.html`);
      if (!res.ok) throw new Error("下載修改版失敗，請再試一次");
      let html = await res.text();
      if ($("#opt-inline") && $("#opt-inline").checked) html = withStyles(html);
      const href = URL.createObjectURL(new Blob([html], { type: "text/html;charset=utf-8" }));
      const a = document.createElement("a");
      a.href = href;
      a.download = "fixed.html";
      a.click();
      setTimeout(() => URL.revokeObjectURL(href), 10000);
      if (r.after) $("#after-out").innerHTML = visibilityBlock(r.after, "修改後（同一組問題）");
      await showPreview(u.submission_id);
      const inlined = $("#opt-inline") && $("#opt-inline").checked;
      $("#page-msg").textContent = `已套用 ${r.applied.length} 份修改並下載 fixed.html${inlined ? "（已內嵌 CSS，可直接打開）" : ""}。原始檔案沒有被更動。`;
      $("#page-msg").scrollIntoView({ behavior: "smooth", block: "center" });
    });
  });
}

$("#upload-form").addEventListener("submit", (e) => {
  e.preventDefault();
  run("檢查中：GEO Agent 分析、Brand Agent 審查…", async () => {
    $("#page-msg").textContent = "";
    $("#upload-out").innerHTML = "";
    const brand = await brandForCheck();
    renderUpload(await api("/api/upload/check", await uploadBody(brand.name)), brand.registered);
  });
});

startPage(async () => {
  await loadBrand();
  // 從品牌資料頁跳過來時，自動選好那個品牌
  const name = new URLSearchParams(location.search).get("brand");
  const hit = name && brandInfo.brands.items.find((x) => x.name.trim() === name.trim());
  if (hit) {
    await selectBrand(hit.brand_id);
    $("#up-html").focus();
  } else {
    fillBrandSelect(brandInfo);
    showBrandFacts();
  }
});
