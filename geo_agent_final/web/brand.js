"use strict";
/* 品牌資料：給品牌經理 */

let editingId = "";

function openBrandForm(data) {
  const form = $("#brand-form");
  form.reset();
  editingId = data ? brandInfo.brands.active : "";
  $("#brand-form-title").textContent = data ? "編輯品牌" : "新增品牌";
  form.querySelector(".new-only").hidden = Boolean(data);
  $("#brand-msg").textContent = "";
  if (data) {
    for (const el of form.elements) {
      if (!el.name) continue;
      if (el.name === "closed_days") el.checked = (data.closed_days || []).includes(el.value);
      else if (el.name === "products") el.value = (data.products || []).map((p) => `${p.name}, ${p.price}`).join("\n");
      else if (el.name === "custom_facts") el.value = (data.custom_facts || []).map((f) => `${f.label} | ${f.value} | ${f.keywords.join(", ")}`).join("\n");
      else if (el.name !== "key_messages" && el.name !== "forbidden") el.value = data[el.name] || "";
    }
  }
  form.hidden = false;
  form.scrollIntoView({ behavior: "smooth", block: "start" });
}

function readBrandForm() {
  const fd = new FormData($("#brand-form"));
  const brand = Object.fromEntries(["name", "name_en", "domain", "business_type", "city", "district", "street",
    "postal_code", "telephone", "opens", "closes", "description"].map((k) => [k, String(fd.get(k) || "")]));
  brand.closed_days = fd.getAll("closed_days");
  brand.products = lines(fd.get("products")).map((line) => {
    const m = line.match(/^(.*?)[,，]\s*(?:NT\$)?\s*(\d{1,3}(?:,\d{3})+|\d+)\s*元?$/);
    if (!m) throw new Error(`產品這一行看不懂：「${line}」。格式是「名稱, 價格」。`);
    return { name: m[1], price: m[2] };
  });
  brand.custom_facts = lines(fd.get("custom_facts")).map((line) => {
    const [label, value, keywords] = line.split(/[|｜]/).map((x) => x.trim());
    if (!label || !value) throw new Error(`官方事實這一行看不懂：「${line}」。格式是「名稱 | 內容」。`);
    return { label, value, keywords: words(keywords) };
  });
  brand.key_messages = lines(fd.get("key_messages"));
  brand.forbidden = words(fd.get("forbidden"));
  return brand;
}

$("#btn-new-brand").addEventListener("click", () => { $("#next-step").innerHTML = ""; openBrandForm(null); });
$("#btn-edit-brand").addEventListener("click", () => openBrandForm(brandInfo.form));
$("#btn-cancel-brand").addEventListener("click", () => ($("#brand-form").hidden = true));

$("#brand-select").addEventListener("change", (e) => run("切換品牌…", async () => {
  await api("/api/brand/select", { brand_id: e.target.value });
  $("#brand-form").hidden = true;
  $("#page-msg").textContent = "";
  $("#next-step").innerHTML = "";
  await loadBrand();
}));

$("#brand-form").addEventListener("submit", (e) => {
  e.preventDefault();
  run("儲存品牌…", async () => {
    try {
      const brand = readBrandForm();
      await api("/api/brand/save", { brand, brand_id: editingId });
      $("#brand-form").hidden = true;
      await loadBrand();
      $("#page-msg").textContent = `已儲存「${brand.name}」。接下來可以用這份官方資料檢查網頁。`;
      $("#next-step").innerHTML = `<a class="btn" href="/?brand=${encodeURIComponent(brand.name)}">用「${esc(brand.name)}」檢查網頁 →</a>`;
    } catch (err) {
      $("#brand-msg").textContent = `沒有儲存：${err.message}`;
    }
  });
});

startPage(loadBrand);
