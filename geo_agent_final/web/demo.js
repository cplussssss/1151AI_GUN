"use strict";
/* 示範：雲葉茶舖。量測 → 分析 → 核准 → 再量測 */

const SHORT = {
  city: "城市", address: "地址", opening_hours: "營業時間", closed_day: "公休日", phone: "電話",
  signature_price: "招牌奶茶", osmanthus_price: "桂花烏龍", takeout: "外送", customization: "甜度冰塊",
};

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
  if (st.memory) rows.push(cupsRow("只靠 AI 記憶", "不讀網頁", st.memory, false));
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

/* ---------------- 量測與分析結果 ---------------- */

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

function renderAnalysis(a) {
  if (!a) { $("#analyze-out").innerHTML = ""; return; }
  const conflicts = a.drafts.filter((d) => d.status === "conflict").length;
  $("#analyze-out").innerHTML = `
    <h3>GEO 問題清單（${a.issues.length} 項）</h3><ul class="issues">${issueList(a.issues)}</ul>
    <h3>修改草稿（${a.drafts.length} 份${conflicts ? `，其中 ${conflicts} 份衝突，預設不勾選` : ""}）</h3>
    <div class="drafts">${draftCards(a.drafts, "draft")}</div>`;
}

async function loadState() {
  const st = await api("/api/state");
  renderCups(st);
  renderMeasure(st.latest || st.memory);
  renderAnalysis(st.analysis);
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
  if (!ids.length) { $("#page-msg").textContent = "請先在步驟 3 勾選要採用的修改。"; return; }
  run("更新官網中…", async () => {
    const r = await api("/api/approve", { draft_ids: ids });
    $("#page-msg").textContent = `已上線 ${r.applied.length} 份修改：${r.applied.join("、")}。按「重新量測」看看 AI 的回答有沒有變。`;
    $("#site-frame").src = "/site/current/index.html?t=" + Date.now();
    await loadState();
  });
});
$("#btn-reset").addEventListener("click", () => {
  if (!confirm("把官網恢復成原始版本，並清除這次的量測與分析結果？")) return;
  run("重置中…", async () => {
    await api("/api/reset", {});
    $("#site-frame").src = "/site/current/index.html?t=" + Date.now();
    $("#page-msg").textContent = "官網已恢復成原始版本。";
    await loadState();
  });
});

document.querySelectorAll(".preview-tabs button").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll(".preview-tabs button").forEach((x) => x.setAttribute("aria-selected", String(x === b)));
  $("#site-frame").src = b.dataset.src + "?t=" + Date.now();
}));

/* 示範固定使用雲葉茶舖；如果目前選的是別的品牌，先切回來 */
startPage(async () => {
  let b = await api("/api/brand");
  if (b.brands.active !== DEMO_ID) await api("/api/brand/select", { brand_id: DEMO_ID });
  await loadBrand();
  await loadState();
});
