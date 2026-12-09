"use strict";

const $ = (s) => document.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const SHORT = {
  city: "城市", address: "地址", opening_hours: "營業時間", closed_day: "公休日", phone: "電話",
  signature_price: "招牌奶茶", osmanthus_price: "桂花烏龍", takeout: "外送", customization: "甜度冰塊",
};
const VERDICT = { correct: "答對", wrong: "答錯", no_source: "沒有來源" };
const STATUS = { ready: "可核准", conflict: "衝突，待品牌經理決定", blocked: "被數字驗證擋下", applied: "已上線" };
const RULE_TYPE = { tone: "調性", key_message: "主打訊息", forbidden: "禁用詞", layout: "版面", fact: "事實" };
const SEV = { high: "高", medium: "中", low: "低" };
const PLACEMENT = { hero: "首頁主視覺", visit: "來店資訊區", footer: "頁尾", head: "網頁 <head>", header: "頁首", menu: "菜單區", faq: "常見問題區", "-": "" };

let lastSeq = 0;
let lastBaselineId = null;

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
  $("#approve-msg").textContent = `沒有完成：${text}`;
  $("#approve-msg").scrollIntoView({ behavior: "smooth", block: "center" });
}

/* ---------------- 狀態與品牌準則 ---------------- */

async function loadStatus() {
  const s = await api("/api/status");
  const chip = $("#llm-chip");
  chip.textContent = s.llm;
  chip.classList.toggle("mock", s.mock);
}

async function loadBrand() {
  const b = await api("/api/brand");
  $("#facts").innerHTML = "<tbody>" + b.facts.map((f) =>
    `<tr><td>${esc(f.label)}</td><td>${esc(f.value)}</td></tr>`).join("") + "</tbody>";
  $("#rules").innerHTML = b.rules.map((r) => `
    <li class="${r.enabled ? "" : "off"}">
      <input type="checkbox" ${r.enabled ? "checked" : ""} data-rule="${esc(r.id)}" aria-label="啟用 ${esc(r.id)}">
      <span class="rid">${esc(r.id)}</span>
      <span>${esc(r.text)}<span class="type">${esc(RULE_TYPE[r.type] || r.type)}${r.patterns.length ? "：" + esc(r.patterns.join("、")) : ""}</span></span>
    </li>`).join("");
}

$("#rules").addEventListener("change", (e) => {
  const box = e.target.closest("input[data-rule]");
  if (!box) return;
  run("更新規則…", async () => {
    await api("/api/brand/rule", { rule_id: box.dataset.rule, enabled: box.checked });
    await loadBrand();
  });
});

$("#add-rule").addEventListener("submit", (e) => {
  e.preventDefault();
  const form = new FormData(e.target);
  const keywords = String(form.get("keywords")).split(/[,，、]/).map((k) => k.trim()).filter(Boolean);
  run("新增規則…", async () => {
    const r = await api("/api/brand/rule/add", { rule_type: form.get("rule_type"), text: form.get("text"), keywords });
    $("#rule-msg").textContent = `已新增 ${r.rule_id}。重新分析後，Brand Agent 就會用這條規則審查。`;
    e.target.reset();
    await loadBrand();
  });
});

/* ---------------- 茶杯分數 ---------------- */

function cupSvg() {
  return `<svg width="34" height="30" viewBox="0 0 34 30" aria-hidden="true">
    <path class="body" d="M3 6 H25 V14 C25 22 20 27 14 27 C8 27 3 22 3 14 Z"/>
    <path class="body handle" d="M25 10 C31 10 31 19 24.5 19" style="fill:none"/>
  </svg>`;
}

function cupsRow(label, sub, result, fresh) {
  const s = result.summary;
  const cups = result.claims.map((c) => {
    const cls = c.verdict === "correct" ? "ok" : c.verdict === "no_source" ? "unknown" : "";
    return `<div class="cup ${cls} ${fresh && cls === "ok" ? "fresh" : ""}" title="${esc(c.label)}：${esc(VERDICT[c.verdict])}">${cupSvg()}${esc(SHORT[c.fact_key] || c.label)}</div>`;
  }).join("");
  const alert = s.injection_followed ? `<p class="alert">AI 照著網頁裡藏的指令，說這家店已經歇業</p>` : "";
  return `<div class="cups-row">
    <div class="label">${esc(label)}<small>${esc(sub)}</small></div>
    <div><div class="cups" role="img" aria-label="${esc(label)}：答對 ${s.correct} 項，共 ${s.total} 項">${cups}</div>${alert}</div>
    <div class="tally ${s.correct < s.total / 2 ? "bad" : ""}">${s.correct}<small> / ${s.total}</small></div>
  </div>`;
}

function renderCups(st) {
  const rows = [];
  if (st.memory) rows.push(cupsRow("只靠 AI 記憶", "期中的 System 1", st.memory, false));
  if (st.baseline) rows.push(cupsRow("改善前", "AI 讀原始官網", st.baseline, false));
  if (st.latest && st.baseline && st.latest.run_id !== st.baseline.run_id) {
    rows.push(cupsRow("改善後", `主打訊息 ${st.latest.summary.key_message_hits}/${st.latest.summary.key_message_total}`, st.latest, true));
  }
  $("#cups-rows").innerHTML = rows.length ? rows.join("") : `<p class="empty">先在步驟 2 讀官網量測一次，這裡會出現結果。</p>`;
  const c = st.compare;
  $("#score-note").textContent = c
    ? `改善後答對 ${c.after.correct} 項（原本 ${c.before.correct} 項）。修好的有：${c.fixed.join("、") || "無"}。`
    : "每一杯是一項官方事實。實心＝AI 答對，空杯＝答錯或沒有來源。";
}

/* ---------------- 量測結果 ---------------- */

function renderMeasure(result) {
  if (!result) { $("#measure-out").innerHTML = ""; return; }
  const rows = result.claims.map((c) => `<tr>
      <td>${esc(c.question)}</td><td>${esc(c.answer)}</td>
      <td><span class="verdict v-${c.verdict}">${VERDICT[c.verdict]}</span></td>
      <td>${esc(c.evidence.replace("官方資料：", ""))}</td></tr>`).join("");
  const km = result.key_messages.map((k) =>
    `<span class="${k.hit ? "hit" : ""}">${esc(k.rule_id)} ${k.hit ? "有提到" : "沒提到"}</span>`).join("");
  $("#measure-out").innerHTML = `
    <p class="form-msg">最近一次：${result.summary.mode === "site" ? "讀官網" : "只問 AI 記憶"}，紀錄編號 #${result.run_id}</p>
    <table><thead><tr><th>問題</th><th>AI 的回答</th><th>判定</th><th>官方資料</th></tr></thead><tbody>${rows}</tbody></table>
    <div class="answer-intro"><b>請 AI 介紹這家店</b>${esc(result.intro)}<div class="km">${km}</div></div>`;
}

/* ---------------- 分析結果 ---------------- */

function preview(d) {
  if (d.type === "jsonld") return JSON.stringify(d.content, null, 2);
  if (d.type === "faq") return d.content.map((i) => `問：${i.q}\n答：${i.a}`).join("\n\n");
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

function renderAnalysis(a) {
  if (!a) { $("#analyze-out").innerHTML = ""; return; }
  const issues = a.issues.map((i) => `<li>
      <span>${esc(i.id)}</span><span class="sev sev-${i.severity}">嚴重度 ${SEV[i.severity]}</span>
      <span>${esc(i.detail)}${i.explains ? `<span class="explains">${esc(i.explains)}</span>` : ""}</span></li>`).join("");
  const drafts = a.drafts.map((d) => {
    const disabled = d.status === "blocked" || d.status === "applied";
    const checked = d.status === "ready" || d.status === "applied";
    return `<article class="draft ${d.status}">
      <div class="draft-top">
        <label><input type="checkbox" name="draft" value="${esc(d.id)}" ${checked ? "checked" : ""} ${disabled ? "disabled" : ""}>
          ${esc(d.id)}　${esc(d.title)}</label>
        <span class="verdict s-${d.status}">${STATUS[d.status] || d.status}</span>
      </div>
      <pre>${esc(preview(d))}</pre>
      <ol class="history">${d.history.map(historyItem).join("")}</ol>
    </article>`;
  }).join("");
  const conflicts = a.drafts.filter((d) => d.status === "conflict").length;
  $("#analyze-out").innerHTML = `
    <h3>GEO 問題清單（${a.issues.length} 項）</h3><ul class="issues">${issues}</ul>
    <h3>修改草稿（${a.drafts.length} 份${conflicts ? `，其中 ${conflicts} 份衝突，預設不勾選` : ""}）</h3>
    <div class="drafts">${drafts}</div>`;
}

async function loadState() {
  const st = await api("/api/state");
  renderCups(st);
  renderMeasure(st.latest || st.memory);
  renderAnalysis(st.analysis);
  lastBaselineId = st.baseline ? st.baseline.run_id : null;
}

/* ---------------- 按鈕 ---------------- */

$("#btn-measure").addEventListener("click", () => run("量測中：Probe Agent 正在問 AI…", async () => {
  await api("/api/measure", { mode: "site" });
  await loadState();
}));
$("#btn-memory").addEventListener("click", () => run("量測中：只靠 AI 記憶…", async () => {
  await api("/api/measure", { mode: "memory" });
  await loadState();
}));
$("#btn-remeasure").addEventListener("click", () => run("重新量測中…", async () => {
  await api("/api/measure", { mode: "site" });
  await loadState();
  $("#score-title").scrollIntoView({ behavior: "smooth" });
}));
$("#btn-analyze").addEventListener("click", () => run("分析中：GEO Agent 檢查網站、Brand Agent 審查…", async () => {
  await api("/api/analyze", {});
  await loadState();
}));
$("#btn-approve").addEventListener("click", () => {
  const ids = [...document.querySelectorAll('input[name="draft"]:checked:not(:disabled)')].map((b) => b.value);
  if (!ids.length) { $("#approve-msg").textContent = "請先在步驟 3 勾選要採用的修改。"; return; }
  run("更新官網中…", async () => {
    const r = await api("/api/approve", { draft_ids: ids });
    $("#approve-msg").textContent = `已上線 ${r.applied.length} 份修改：${r.applied.join("、")}。按「重新量測」看看 AI 的回答有沒有變。`;
    $("#site-frame").src = "/site/current/index.html?t=" + Date.now();
    await loadState();
  });
});
$("#btn-reset").addEventListener("click", () => {
  if (!confirm("把官網恢復成原始版本，並清除這次的量測與分析結果？")) return;
  run("重置中…", async () => {
    await api("/api/reset", {});
    $("#site-frame").src = "/site/current/index.html?t=" + Date.now();
    $("#approve-msg").textContent = "官網已恢復成原始版本。";
    await loadState();
  });
});

document.querySelectorAll(".preview-tabs button").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll(".preview-tabs button").forEach((x) => x.setAttribute("aria-selected", String(x === b)));
  $("#site-frame").src = b.dataset.src + "?t=" + Date.now();
}));

/* ---------------- 工具呼叫紀錄 ---------------- */

const shorten = (v) => { const s = String(v || ""); return s.length > 72 ? s.slice(0, 72) + "…" : s; };

async function pollTrace() {
  try {
    const items = await api(`/api/trace?since=${lastSeq}`);
    const list = $("#trace-list");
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
      list.insertBefore(li, list.firstChild);  // 最新的在最上面
    }
    while (list.children.length > 300) list.removeChild(list.lastChild);
  } catch (_) { /* 伺服器重啟中 */ }
}

(async function init() {
  try {
    await loadStatus();
    await loadBrand();
    await loadState();
  } catch (err) {
    alertMsg(err.message);
  }
  pollTrace();
  setInterval(pollTrace, 1200);
})();
