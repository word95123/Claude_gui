# 修改清單

## 2027-01-02：每個對話各自記得主要 agent 與模型

- 原本存在瀏覽器的全域設定，換對話後會沿用另一個對話的選擇。改為存在對話檔的 `pick`，切換對話、重新整理、重啟伺服器或換裝置都會還原；新對話沿用目前畫面上的選擇。
- 以前的對話沒有這份紀錄，會依最後一輪實際執行的 AI 判斷 Claude 或 GPT。需重啟伺服器。

## 2027-01-02：圖片處理不再呼叫 Gemini

- 圖片處理 agent 改跟著主要 agent：選 Claude 時由 Claude 畫成 SVG，選 ChatGPT 時用 Codex 內建的生圖工具。Claude 不能生成寫實照片。
- `agents.json` 新增 `images` 欄位；`/uploads/` 的 SVG 可以在對話裡顯示，直接開網址仍是下載。API 版本 24（需重啟伺服器）。
- Gemini agent、AI 討論與 `tools/gemini.py` 保留。

## 2027-01-02：對話不再存圖片的原始內容

- AI 工具讀到的圖片以原始位元組存入 uploads/tool-…，相同格式與內容共用檔案。展開工具結果可看圖片。搬移資料請一起保留 history/ 與 uploads/。
- 載入或完整儲存未執行的對話時，若達 32 MiB（40 MiB 的 80%）且有可分離的內嵌工具圖片，會先將完整 JSON 備份至 history/backups/，再分離圖片。不刪文字、原圖或備份。若要還原，請先停止服務，將備份複製回 history/ 並改回原對話 ID.json，重新載入仍會觸發整理。
- 太大的對話儲存時會說明原因，不再只顯示 Failed to fetch。需重啟伺服器。
- 工具的輸入與結果每段最多存 20000 字，Shell 輸出只留最後約 20 萬字；模型看到的內容不受影響。
- 對話超過 30 MB 會提醒，超過 38 MB 就不再執行，請開新對話；有內容沒存到時，關閉或重新整理分頁前會先詢問。

## 2027-01-02：用量面板可以看審核 AI

- 用量跟著選的 AI 顯示 Claude 或 GPT；⟳ 旁的「審核 AI」按鈕展開審查者的剩餘額度，開關會記住。收起時不會多查。

## 2027-01-02：💡 改為建議接著處理的事項

- 原本是預測使用者的下一句話，改為建議下一個該處理的工作：優先挑還沒完成或失敗的，其次是待確認事項，最後才是後續工作。需重啟伺服器。

## 2027-01-01：多個對話可以同時執行

| 項目 | 內容 |
|---|---|
| `static/index.html` | 每個對話各自記錄執行狀態、草稿與附件；停止只影響目前顯示的對話；最多同時 5 個（包含助理），保留一條瀏覽器連線給停止與存檔 |
| 測試 | 擴充 `tests/test_ui.py` |

## 2026-12-31：審查的 AI 可以選模型

| 項目 | 內容 |
|---|---|
| `static/index.html` | 「AI 討論」每個審查者旁加模型選單；審查卡片與關係圖標出模型 |
| `server.py`、`tools/ai_mcp.py` | 把選的模型傳給審查者；名稱不合法就回報錯誤，不能用時顯示無法參與，不自動換；API 版本 22（需重啟伺服器） |
| 測試 | 擴充 `tests/test_discuss.py`、`tests/test_ui.py` |

## 2026-12-31：下一步建議

- 輸入框下方的 💡 預設關閉，設定會保存在瀏覽器。灰字建議可按 Tab 或點按鈕填入，不會送出。
- Claude、GPT、Gemini 和圖形模式完成後，開啟此功能會額外把當輪問題及回覆文字交給 Claude Haiku。Shell、停止和失敗時略過。
- 新增 `POST /api/suggest`，停用工具、外部 MCP 和工作階段保存。重啟伺服器後由設定 API 的 `suggest` 欄位控制是否顯示開關。

## 2026-12-30：拿掉關係圖下方的 ChatGPT agent

| 項目 | 內容 |
|---|---|
| `agents.json` | 移除 ChatGPT agent，不再出現方塊，也不會被分派；要用 ChatGPT 改點最上面切換主要 agent |
| `server.py` | 點名 ChatGPT 時提示怎麼切換，不讓其他模型代替它回答；API 版本 21（需重啟伺服器） |
| 測試 | 擴充 `tests/test_graph.py`、`tests/test_ui.py` |

## 2026-12-30：程式開發的 AI 討論可以審查多次

| 項目 | 內容 |
|---|---|
| `agents.json` | 新增 `discuss_rounds`；程式開發設為 3，其他 agent 維持一次 |
| `tools/ai_mcp.py`、`server.py` | 不同意時修改後再送審，並附上次的意見；同意、無法參與、到達上限或內容沒有修改時不送出；API 版本 20（需重啟伺服器） |
| `static/index.html` | 審查卡片與關係圖顯示第幾次；被擋下的詢問不會蓋掉原本的結論 |
| 測試 | 擴充 `tests/test_discuss.py`、`tests/test_ui.py` |

## 2026-12-30：中繼看得懂對 agent 的回覆

原因：中繼每次只收到最新一則訊息，不知道 agent 剛問了什麼，回「3」或「同意」會被當成新問題交給一般問答。

| 項目 | 內容 |
|---|---|
| `static/index.html`、`server.py` | 分派時附上最近 3 輪對話；回答會交回提問的 agent，交辦說明寫出所選的內容；分不清在回答誰時先確認；API 版本 19（需重啟伺服器） |
| 測試 | 擴充 `tests/test_graph.py`、`tests/test_ui.py` |

## 2026-12-30：模型選單顯示版本與說明

| 項目 | 內容 |
|---|---|
| `static/index.html` | 模型選單改為兩行（名稱與版本、用途），舊版本收在「更多版本」；關係圖也顯示版本；GPT 訂閱模式可以選模型 |
| `server.py`、`openai_codex.py` | 新增 `/api/models`，向 Claude Code 與 Codex 查詢模型清單（不呼叫模型）；API 版本 18（需重啟伺服器） |
| 測試 | 擴充 `tests/test_graph.py`、`tests/test_codex.py`、`tests/test_ui.py` |

## 2026-12-30：拿掉「＋外部」按鈕

| 項目 | 內容 |
|---|---|
| `static/index.html` | 移除按鈕與選單；Gemini、ChatGPT agent 改為在訊息裡點名後才顯示（取代測試目標 4-1、4-2 的按鈕） |
| 測試 | 更新 `tests/test_ui.py` |

## 2026-12-30：底層路徑預設收起

| 項目 | 內容 |
|---|---|
| `static/index.html` | 底層路徑改由「對話對象」旁的小圖示展開，會記住展開與否 |
| 測試 | 擴充 `tests/test_ui.py` |

## 2026-12-30：Claude 與 GPT 的權限分開

| 項目 | 內容 |
|---|---|
| `static/index.html` | 權限選單隨執行的 AI 切換並分開記；GPT 預設唯讀，選項為唯讀、可改檔、全部允許 |
| `server.py` | 依實際執行的 AI 套用權限；執行者不是主要 agent 那一家時取較嚴格的；API 版本 17（需重啟伺服器） |
| `openai_codex.py`、`tools/ai_mcp.py` | 審查時不載入使用者的 MCP 與 hooks（Codex `--ignore-user-config`、Claude `--safe-mode`） |
| 測試 | 擴充 `tests/test_discuss.py`、`tests/test_ui.py` |

## 2026-12-30：主要 agent 可選 Claude 或 GPT，審查只有一次

| 項目 | 內容 |
|---|---|
| `static/index.html` | 關係圖最上面可選 Claude（預設）或 ChatGPT，下面是中繼；審查時標籤發亮、虛線順時針轉動，結果以 ✓ / ✕ 顯示並沿線傳回主要 agent |
| `server.py` | 選 GPT 時，沒有指定 `provider` 與 `allowed_tools` 的 agent 改由 Codex 執行，session 分開存；API 版本 16（需重啟伺服器） |
| `openai_codex.py` | Codex 可掛 MCP；MCP 工具的結果只取文字 |
| `tools/ai_mcp.py` | 新增 Claude 審查者（只能讀檔）；每個 AI 每次執行只審查一次 |
| `agents.json` | `router.name` 改為「中繼」 |
| 測試 | 擴充 `tests/test_discuss.py`、`tests/test_ui.py` |

## 2026-12-30：選擇參與討論的 AI、模型選單移到輸入框

| 項目 | 內容 |
|---|---|
| `static/index.html` | 「AI 討論」可勾選要參與的 AI；模型選單從頂端移到輸入框下方，模式按鈕的右邊 |
| `server.py` | `discuss` 改收 AI 代號清單（`true` 仍代表全部）；API 版本 15（需重啟伺服器） |
| 測試 | 擴充 `tests/test_discuss.py`、`tests/test_ui.py` |

## 2026-12-30：頂端工具列固定一排

| 項目 | 內容 |
|---|---|
| `static/index.html` | 工具列不再換行；目錄欄吃剩餘空間，寬度不足時先縮欄位、再收起文字標籤，手機寬度可左右滑 |
| 測試 | `tests/test_ui.py` 檢查各種寬度都是一排 |

## 2026-12-30：CLI 模式可切換 Claude / GPT

| 項目 | 內容 |
|---|---|
| `static/index.html` | 「對話」改名為「CLI 模式」，新增「CLI」選單；模型選單只列目前 CLI 的模型，並各自記住上次的選擇。`CLIS` 是擴充點，Gemini 保留為範例 |
| `server.py` | GPT 支援斜線指令（`CODEX_SLASH`），對應到 `codex` 的子指令 |
| 測試 | 擴充 `tests/test_codex.py`、`tests/test_ui.py` |

## 2026-12-30：AI 討論

Claude 主導，動手前透過 MCP 請 ChatGPT（Codex）與 Gemini 審查方案，再整合意見。說明見 README「AI 討論」。

| 項目 | 內容 |
|---|---|
| 新增 `tools/ai_mcp.py` | 本機 MCP server，提供 `ask_gpt`、`ask_gemini`；GPT 唯讀 |
| `server.py` | 圖形模式執行 Claude agent 時掛上 MCP 並附上討論流程；API 版本 14（需重啟伺服器） |
| `agents.json` | 新增 `discuss` 欄位：程式開發、文件撰寫、資料分析 |
| `static/index.html` | MCP 面板新增「💬 AI 討論」開關；審查結果顯示結論與意見，關係圖的底層路徑也會列出 |
| `static/index.html` | 關係圖中會討論的 agent 下方列出審查者與進度；開關時節點不位移 |
| 測試 | 新增 `tests/test_discuss.py`，擴充 `tests/test_ui.py` |

## 2026-12-28：ChatGPT 支援 API 與訂閱

| 項目 | 內容 |
|---|---|
| 新增 `openai_codex.py` | 授權設定、執行 Codex CLI、把 Codex 事件轉成網頁看得懂的格式 |
| `server.py` | 新增 `/api/openai*`；對話模式與圖形模式都能使用 GPT；API 版本 12（需重啟伺服器） |
| `static/index.html` | 新增「🤖 ChatGPT」設定卡與 GPT 模型選單 |
| `agents.json` | ChatGPT agent 改為直接執行，不再由 Claude 轉交；因此也不再用 `tools/openai_chat.py` 生圖 |
| 忽略清單、`pack.ps1` | 排除 `openai_settings.json` |
| 測試 | 新增 `tests/test_codex.py`、`tests/fake_codex.py`，擴充 `tests/test_ui.py` |

### 設計決定

- API 與訂閱共用 Codex CLI，以對話目錄為主要目錄，權限依照網頁選單。
- 授權是本機設定，只能在執行伺服器的電腦上修改。
- 不自動切換授權方式，避免不知不覺產生費用。

### 待辦

- [ ] **登入憑證**：理論上授權後會有一組資料可以存取（類似 Claude）。目前不讀取、不保存，也不寫死路徑，全部交給官方 `codex login`。之後有需要再評估。
- [ ] **用真實帳號驗證**：目前沒有 ChatGPT 帳號。要確認登入流程、實際可用的模型，以及訂閱模式扣的是方案額度。
