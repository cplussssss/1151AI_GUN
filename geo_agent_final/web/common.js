"use strict";
/* 各頁共用：工具函式、狀態標籤、品牌資料顯示、草稿卡片、MCP 呼叫紀錄 */

const $ = (s) => document.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const lines = (v) => String(v || "").split(/\n/).map((x) => x.trim()).filter(Boolean);
const words = (v) => String(v || "").split(/[,，、]/).map((x) => x.trim()).filter(Boolean);

const VERDICT = { correct: "答對", wrong: "答錯", no_source: "沒有來源" };
const STATUS = { ready: "可核准", conflict: "衝突，待品牌經理決定", blocked: "被數字驗證擋下", applied: "已上線" };
const RULE_TYPE = { tone: "調性", key_message: "主打訊息", forbidden: "禁用詞", layout: "版面", fact: "事實" };
const SEV = { high: "高", medium: "中", low: "低" };
const PLACEMENT = { hero: "首頁主視覺", visit: "來店資訊區", footer: "頁尾", head: "網頁 <head>", header: "頁首", menu: "菜單區", faq: "常見問題區", "-": "" };
const DEMO_ID = "cloudleaf";

let lastSeq = 0;
let brandInfo = null;

async function api(path, body) {
  const opts = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `伺服器錯誤（${res.status}）`);
  return data;
}

async function run(label, fn) {
  const buttons = document.querySelectorAll("button");
  buttons.forEach((b) => (b.disabled = true));
  $("#busy").hidden = false;
  $("#busy-text").textContent = label;
  try {
    await fn();
  } catch (err) {
    alertMsg(err.message);
  } finally {
    buttons.forEach((b) => (b.disabled = false));
    $("#busy").hidden = true;
    pollTrace();
  }
}

function alertMsg(text) {
  const box = $("#page-msg");
  if (!box) { window.alert(text); return; }
  box.textContent = `沒有完成：${text}`;
  box.scrollIntoView({ behavior: "smooth", block: "center" });
}

async function loadStatus() {
  const s = await api("/api/status");
  const chip = $("#llm-chip");
  chip.textContent = s.llm;
  chip.classList.toggle("mock", s.mock);
}

/* ---------------- 品牌資料（品牌資料頁、示範頁都會用到） ---------------- */

async function loadBrand() {
  const b = await api("/api/brand");
  brandInfo = b;
  const sel = $("#brand-select");
  if (sel) {
    sel.innerHTML = b.brands.items.map((x) =>
      `<option value="${esc(x.brand_id)}" ${x.brand_id === b.brands.active ? "selected" : ""}>${esc(x.name)}${x.demo ? "（示範）" : ""}</option>`).join("");
  }
  const list = $("#brand-list");
  if (list) list.innerHTML = b.brands.items.map((x) => `<option value="${esc(x.name)}"></option>`).join("");
  const edit = $("#btn-edit-brand");
  if (edit) edit.hidden = b.brands.active === DEMO_ID;
  if ($("#facts")) {
    $("#facts").innerHTML = "<tbody>" + b.facts.map((f) =>
      `<tr><td>${esc(f.label)}</td><td>${esc(f.value)}</td></tr>`).join("") + "</tbody>";
  }
  if ($("#rules")) {
    $("#rules").innerHTML = b.rules.map((r) => `
      <li class="${r.enabled ? "" : "off"}">
        <input type="checkbox" ${r.enabled ? "checked" : ""} data-rule="${esc(r.id)}" aria-label="啟用 ${esc(r.id)}">
        <span class="rid">${esc(r.id)}</span>
        <span>${esc(r.text)}<span class="type">${esc(RULE_TYPE[r.type] || r.type)}${r.patterns.length ? "：" + esc(r.patterns.join("、")) : ""}</span></span>
      </li>`).join("");
  }
  return b;
}

if ($("#rules")) {
  $("#rules").addEventListener("change", (e) => {
    const box = e.target.closest("input[data-rule]");
    if (!box) return;
    run("更新規則…", async () => {
      await api("/api/brand/rule", { rule_id: box.dataset.rule, enabled: box.checked });
      await loadBrand();
    });
  });
}

if ($("#add-rule")) {
  $("#add-rule").addEventListener("submit", (e) => {
    e.preventDefault();
    const form = new FormData(e.target);
    run("新增規則…", async () => {
      const r = await api("/api/brand/rule/add", { rule_type: form.get("rule_type"), text: form.get("text"), keywords: words(form.get("keywords")) });
      $("#rule-msg").textContent = `已新增 ${r.rule_id}。重新分析後，Brand Agent 就會用這條規則審查。`;
      e.target.reset();
      await loadBrand();
    });
  });
}

/* ---------------- 問題清單與草稿卡片（檢查頁、示範頁共用） ---------------- */

function preview(d) {
  if (d.type === "jsonld") return JSON.stringify(d.content, null, 2);
  if (d.type === "faq" || d.type === "geo_answers") return d.content.map((i) => `問：${i.q}\n答：${i.a}`).join("\n\n");
  if (d.type === "img_alt") return Object.entries(d.content).map(([k, v]) => `${k}：${v}`).join("\n");
  if (Array.isArray(d.content)) return d.content.join("\n");
  return String(d.content);
}

function historyItem(h) {
  const cls = h.action === "退回" || h.action === "數字驗證未通過" ? "reject" : (h.action === "通過" || h.action === "數字驗證通過") ? "pass" : "";
  const where = h.placement && PLACEMENT[h.placement] ? `（放在${PLACEMENT[h.placement]}）` : "";
  const why = (h.reasons || []).concat(h.discarded || []);
  return `<li><span class="who">${esc(h.who)}</span> <span class="${cls}">${esc(h.action)}${esc(where)}</span>${why.length ? `<span class="why">：${esc(why.join("；"))}</span>` : ""}</li>`;
}

function issueList(issues) {
  return issues.map((i) => `<li>
      <span>${esc(i.id)}</span><span class="sev sev-${i.severity}">嚴重度 ${SEV[i.severity]}</span>
      <span>${esc(i.detail)}${i.explains ? `<span class="explains">${esc(i.explains)}</span>` : ""}</span></li>`).join("");
}

const VISIBLE_TYPES = new Set(["geo_summary", "geo_answers", "faq", "info_block", "menu_text"]);

function draftCards(list, boxName) {
  return list.map((d) => {
    const disabled = d.status === "blocked" || d.status === "applied";
    // 會在畫面上新增內容的草稿，上傳的真實網頁預設不勾選：我們不知道你的版面，硬插入容易跑版
    const keepOff = boxName === "updraft" && VISIBLE_TYPES.has(d.type);
    const checked = (d.status === "ready" && !keepOff) || d.status === "applied";
    const title = `${esc(d.id)}　${esc(d.title)}`;
    return `<article class="draft ${d.status}">
      <div class="draft-top">
        <label>${boxName ? `<input type="checkbox" name="${boxName}" value="${esc(d.id)}" ${checked ? "checked" : ""} ${disabled ? "disabled" : ""}>` : ""}
          ${title}</label>
        ${boxName && VISIBLE_TYPES.has(d.type) ? `<span class="verdict v-no_source">${keepOff ? "會新增畫面內容，預設不套用" : "會新增畫面內容"}</span>` : ""}
        <span class="verdict s-${d.status}">${!boxName && d.status === "ready" ? "建議採用" : STATUS[d.status] || d.status}</span>
      </div>
      <pre>${esc(preview(d))}</pre>
      ${d.snippet ? `<details class="snippet"><summary>複製 HTML 片段，自己放進網頁合適的位置</summary><pre>${esc(d.snippet)}</pre><button type="button" class="btn ghost" data-copy>複製</button></details>` : ""}
      ${d.replaces && d.replaces.length ? `<p class="form-msg">這份內容和圖片重複：${esc(d.replaces.join("、"))}。預設保留原圖，文字收在圖片下方的摺疊區。</p>` : ""}
      <ol class="history">${d.history.map(historyItem).join("")}</ol>
    </article>`;
  }).join("");
}

document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-copy]");
  if (!b) return;
  try {
    await navigator.clipboard.writeText(b.parentElement.querySelector("pre").textContent);
    b.textContent = "已複製";
  } catch (_) {
    b.textContent = "請手動選取上方文字複製";
  }
  setTimeout(() => (b.textContent = "複製"), 2000);
});

/* ---------------- MCP 工具呼叫紀錄 ---------------- */

const shorten = (v) => { const s = String(v || ""); return s.length > 72 ? s.slice(0, 72) + "…" : s; };

async function pollTrace() {
  const list = $("#trace-list");
  if (!list) return;
  try {
    const items = await api(`/api/trace?since=${lastSeq}`);
    for (const t of items) {
      lastSeq = Math.max(lastSeq, t.seq);
      const li = document.createElement("li");
      if (t.kind === "tool") {
        li.className = t.ok ? "" : "t-fail";
        li.innerHTML = `<span class="agent">${esc(t.agent)}</span> → <span class="tool">${esc(t.text)}</span>
          <div class="meta">${t.ok ? `${t.ms} ms` : "失敗"}・${esc(shorten(t.preview))}</div>`;
      } else if (t.kind === "denied") {
        li.className = "t-denied";
        li.innerHTML = `<span class="agent">${esc(t.agent)}</span> 被拒絕使用 <span class="tool">${esc(t.text)}</span>`;
      } else {
        li.className = { phase: "t-phase", llm: "t-llm", error: "t-fail" }[t.kind] || "t-step";
        li.innerHTML = `${t.kind === "phase" ? "" : `<span class="agent">${esc(t.agent)}</span>：`}${esc(t.text)}`;
      }
      list.insertBefore(li, list.firstChild);
    }
    while (list.children.length > 300) list.removeChild(list.lastChild);
  } catch (_) { /* 伺服器重啟中 */ }
}

/* 工具呼叫紀錄預設隱藏，只給自己看：網址加 ?trace=1 開啟（會記住），?trace=0 關閉 */
function traceEnabled() {
  const q = new URLSearchParams(location.search).get("trace");
  if (q !== null) localStorage.setItem("showTrace", q === "0" ? "" : "1");
  return localStorage.getItem("showTrace") === "1";
}

async function startPage(init) {
  const showTrace = traceEnabled();
  document.body.classList.toggle("show-trace", showTrace);
  try {
    await loadStatus();
    await init();
  } catch (err) {
    alertMsg(err.message);
  }
  if (!showTrace) return;
  pollTrace();
  setInterval(pollTrace, 1200);
}
