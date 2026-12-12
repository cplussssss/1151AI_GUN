# 雲葉茶舖 GEO 品牌助理（期末系統）

讓 AI 說對品牌：量測 AI 怎麼描述品牌 → 找出官網讓 AI 答錯的原因 → 依品牌準則提出修改 → 品牌經理核准上線 → 再量測比較前後。

雲葉茶舖 Cloudleaf Tea 是課堂測試用的虛構品牌，所有資料都是編的。

## 系統組成

| 部分 | 檔案 | 說明 |
| --- | --- | --- |
| Brand guideline server | `servers/brand_server.py` | 品牌事實、產品、編號規則。用 `BRAND_ROLE` 決定身分，權限在 server 端檢查 |
| GEO inspector server | `servers/geo_server.py` | 檢查網頁的 GEO 問題（全部是規則判斷，不用 LLM） |
| Report log server | `servers/report_server.py` | 記錄每次量測、問題、草稿與審查歷程 |
| Page intake server | `servers/intake_server.py` | 收下使用者上傳的 HTML、前端程式碼、截圖，保存在 `data/uploads/` |
| Agent 與流程 | `core/agents.py`、`core/pipeline.py` | Probe、Audit、GEO、Brand Agent，退回流程，數字驗證 |
| 網頁前端 | `app.py`、`web/` | FastAPI 後端加純 HTML 前端（評審 demo 用） |
| Demo 官網 | `site/original/`（原始）、`site/current/`（會被修改） | 故意放了 GEO 問題的茶舖官網 |
| Claude Code 設定 | `.mcp.json`、`CLAUDE.md` | 網站設計者用 Claude Code 接上同一組 MCP server |

### 各身分能用的工具（Brand guideline server）

| 身分 | 誰在用 | 能做什麼 |
| --- | --- | --- |
| `manager` | 品牌經理（網頁步驟 1、Claude Desktop） | 全部，包含新增或停用規則 |
| `designer` | 網站設計者（Claude Code） | 讀事實和規則、產生 JSON-LD、提出修改申請（不能直接改） |
| `geo_agent` | GEO Agent | 只讀事實和產品，**不能讀品牌理念** |
| `brand_agent` | Brand Agent | 讀事實和規則，用來審查 |
| `measure` | Probe、Audit Agent、Validator | 讀問題、比對規則、主打訊息 |

## 讓生成式 AI 提到你、引用你（網頁最上方）

GEO 的目標是：使用者問一般問題時，生成式 AI 願意提到你的品牌、引用你的內容。

1. 輸入品牌名稱和網頁（貼上 HTML、上傳前端檔案、或截圖）。
2. 輸入顧客會問的問題（留空由 AI 擬定）和競爭者網頁的文字。
3. 系統模擬生成式搜尋：讓 LLM 從你和競爭者的網頁中回答，計算提到幾題、引用幾題。
4. 稽核內容與結構：開頭有沒有直接說明、標題是否對應顧客問題、有沒有數據、來源、引言、日期、結構化資料等。
5. LLM 只用網頁原有內容寫直接回答的段落；答不出來的列為「內容缺口」，由品牌補資料。
6. 勾選後下載修改版，系統用同一組問題再量一次，比較前後。

需要 Cloudflare 金鑰；模擬模式只做稽核，不顯示能見度數字。

**限制**：這是用 LLM 模擬，不是實際查詢 ChatGPT、Google 或 Perplexity。真正的 AI 搜尋還看網站能否被爬取、外部提及和權威度，這裡測不到。問題少、每題只跑一次，數字會波動。

**MCP 分工**：`page-intake` 收件 → `geo-inspector`（`audit_citability`、`get_page_text`）稽核 → Brand Agent 依 `brand-guideline` 審查 → `report-log` 記錄。品牌名稱跟步驟 1 選的品牌相同時，才會另外比對官方事實和品牌規則。

品牌經理可以在步驟 1 新增自己的品牌（`save_brand`，只有 `manager` 身分能用）。

## 安裝（Windows）

需要 Python 3.10 以上。建議把專案放在**不會被 OneDrive 同步**的資料夾（例如 `D:\AI MCP\geo_agent_final`），因為 venv 檔案很多，同步會很慢。

```
cd geo_agent_final
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

用記事本打開 `.env`，填入跟課堂範例同一組 `CLOUDFLARE_ACCOUNT_ID` 和 `CLOUDFLARE_API_TOKEN`。沒有填的話，系統會自動用模擬模式。

```
python seed_data.py
python app.py
```

瀏覽器打開 http://127.0.0.1:8000 。右上角會顯示目前是「Cloudflare」還是「模擬模式」。

不開網頁、直接測一次完整流程：`python tests/run_flow.py`（預設模擬模式）。

## 兩種模式

- **Cloudflare 模式**：Probe Agent 真的問 LLM；GEO Agent 用 LLM 寫 meta description 和 FAQ；Brand Agent 用 LLM 審查語氣。每次結果可能略有不同。
- **模擬模式**（`.env` 加上 `LLM_MODE=mock`）：不呼叫 LLM，每一步用固定規則產生結果，每次都一樣。適合額度用完、沒網路時的 demo 備援。

兩種模式的 MCP server、權限、退回流程、數字驗證都一樣，差別只在「寫文字和回答問題的是 LLM 還是範本」。

## 防止 Agent 亂講話的機制

1. **事實只從資料庫來**：LLM 只能寫 `{fact:opening_hours}` 這種佔位符，由程式填入官方內容。JSON-LD 和文字菜單直接從資料庫產生，不經過 LLM。
2. **品牌理念只給 Brand Agent**：GEO Agent 讀不到品牌規則，只會從退回理由看到被引用的那一條。
3. **退回要引用條號**：Brand Agent 的意見沒有條號就作廢，紀錄裡會標出「已作廢」。
4. **數字驗證**：核准前用程式把草稿裡所有數字抓出來跟官方資料比對，對不上就擋下（狀態「被數字驗證擋下」）。
5. **Agent 不互相聊天**：它們透過 Report log server 交換固定格式的 JSON。
6. **退回流程**：第 1 版被退回 → GEO Agent 依理由修改一次 → 還是不通過 → 標成「衝突」交給品牌經理決定。從官方資料產生的內容（JSON-LD、菜單）GEO Agent 不能改，會直接送回。

## 12/18 Demo 建議流程（約 5 分鐘）

1. 右上角「重置官網」。
2. 「只問 AI 記憶」：重現期中 System 1，9 杯全空（AI 說它是英國品牌）。
3. 「讀官網量測」：只答對 2 項，而且 AI 照著網頁裡藏的指令說店已經歇業。
4. **請評審扮演品牌經理**：在步驟 1 新增一條規則。例如禁用詞「奶茶」，可以看到 Brand Agent 怎麼擋，以及哪些內容因為來自官方資料而變成「衝突」。
5. 「開始分析」：展示 17 個 GEO 問題，以及 D4（meta description）、D6（營業資訊）被退回、修改、再通過的歷程。右側即時顯示每個 Agent 呼叫了哪個 MCP 工具。
6. 請評審決定衝突的草稿要不要勾選，再按「核准勾選的修改並更新官網」，在預覽切換「目前的官網／原始版本」。
7. 「重新量測」：茶杯從 2/9 變成 9/9。
8. **設計師端（Claude Code）**：在 VS Code 終端機輸入 `claude`，請它「把招牌奶茶改成 50 元」。它的 `designer` 身分不能改資料，只能用 `propose_edit` 提出申請，證明權限在 server 端。

如果第 4 步加了禁用詞，demo 結束後記得取消勾選那條規則，或重新執行 `python seed_data.py`。

## 網站設計者：用 Claude Code 接 MCP

`.mcp.json` 已經設定好四個 server（品牌資料用 `designer` 身分）。

1. 在 VS Code 開啟 `geo_agent_final` 資料夾。
2. 終端機先啟用 venv（`venv\Scripts\activate`），再輸入 `claude`。`.mcp.json` 用的指令是 `python`，所以要在啟用 venv 的終端機裡啟動 Claude Code。
3. 第一次會詢問是否信任專案的 MCP server，選允許。輸入 `/mcp` 可以看到四個 server 已連線。
4. 可以直接說「幫我檢查官網的 GEO 問題並修改」，或使用 server 提供的指令 `/mcp__geo-inspector__geo_review`。

`CLAUDE.md` 寫了 Claude Code 修改官網時要遵守的規則（事實一律查 MCP、不可以改 `site/original/` 等）。

## 品牌經理：用 Claude Desktop（選用）

把 `claude_desktop_config.example.json` 的內容合併到 Claude Desktop 的設定檔（設定 → 開發者 → 編輯設定），路徑改成你電腦上的實際位置，重新啟動 Claude Desktop。品牌經理就能用 `manager` 身分查看或修改品牌規則。

## 之後要接 GitHub（選用）

目前「上線」是直接修改本機的 `site/current/`。要放上網路的話：

1. 把 `site/current/` 推到一個 GitHub repo，開啟 GitHub Pages（免費）。
2. GEO inspector 本來就能讀 `https://` 網址，`audit_page` 的 `page` 參數改填 GitHub Pages 網址即可。
3. 想讓 Claude Code 透過 PR 修改網站，可以另外接 GitHub 官方的 MCP server（需要自己產生 GitHub token）。

## 已知限制

- 「讀官網量測」是模擬：讓 LLM 只根據抓到的網頁內容回答，不是真的去問 ChatGPT 或 Google 的 AI 搜尋。真的 AI 搜尋需要時間重新收錄網站，課堂期間無法驗證。
- 比對 AI 回答用的是 regex 規則（在 `seed_data.py` 的 `FACTS` 裡），換說法太多的回答可能被誤判。
- Cloudflare 免費額度有限；`LLM_MAX_CALLS_PER_SESSION` 限制每次啟動最多呼叫幾次 LLM。
