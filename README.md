# Claude GUI

類似 claude.ai 的本機網頁介面：在瀏覽器輸入文字或貼上圖片，由這台電腦上的 [Claude Code](https://docs.anthropic.com/en/docs/claude-code) CLI 實際執行，並即時串流顯示結果；也可以改用 ChatGPT（Codex CLI）、Gemini，或直接執行 PowerShell / bash 指令。

- 只用 Python 標準函式庫，**不需要安裝任何套件**
- 前端是單一 HTML 檔，不需要 build

> ⚠️ 這個工具會在你的電腦上**真的執行指令**。網頁一律需要密碼（自動產生），請不要用 `--no-token` 對外開放。

## 畫面

![Claude GUI 主畫面：左側對話列表、中間 Agent 關係圖與輸入框、右側工具面板](docs/claude_gui.png)

*圖形模式的主畫面，右側已展開 🧰 工具面板*

- **左側**：對話列表，可新增、切換對話
- **中間**：最上面是模式、權限與目錄；接著是 Agent 關係圖，顯示訊息分派給哪個 agent；下方是對話內容與輸入框，輸入框裡可以選模型
- **右側**：工具面板，包含圖形模式開關、助理（今日摘要）、Claude / GPT 用量、Plugin 搜尋與安裝

### MCP 面板

<img src="docs/mcp.png" width="300" alt="MCP 面板：AI 討論開關與審查者、ChatGPT 授權方式、Gemini 設定狀態">

點 🧰 左邊的 MCP 圖示打開，跟工具面板一次只會開一個：

- **💬 AI 討論**：開關、要參與審查的 AI，以及各自使用的模型（見 [AI 討論](#ai-討論)）
- **🤖 ChatGPT**：選擇用 API key 或 ChatGPT 訂閱（見 [ChatGPT](#chatgptapi-或訂閱)）
- **🔑 Gemini**：設定 API key（見 [Gemini 聊天](#gemini-聊天)）

### 助理視窗

![助理視窗：上方是重點、Email、天氣、JIRA 分類標籤，下方是今天的重點摘要](docs/assistant2.png)

*按「今日摘要」跳出的助理視窗，每個主題一個分類標籤（圖中為範例資料）*

## 功能

- **CLI 模式**：上方的「CLI」選單可切換 Claude（`claude -p`）或 GPT（`codex exec`），輸入框下方的模型選單跟著換，點開可看各模型的版本與用途（資料來自兩家的 CLI，跟 `/model` 相同）；切換後會開新對話。Gemini CLI 還沒接，選單上保留位置作為擴充範例
- **執行過程**：即時顯示文字、工具呼叫（可展開看輸入與結果）、花費與耗時
- **斜線指令**：輸入 `/help` 看目前的 CLI 支援哪些。GPT 有 `/status`、`/mcp`、`/plugin`、`/features`、`/doctor` 等，會執行對應的 `codex` 子指令；Claude 可直接輸入 `/context`、`/cost`、`/model`、skills 等（交給 `claude -p`，不花費額度）；`/plugin`、`/mcp list`、`/doctor` 這類互動式指令會改用對應的 CLI 子指令執行（例如 `/plugin install frontend-design@claude-plugins-official` → `claude plugin install …`）。輸入 `/help` 看完整用法
- **多輪對話**：用 `--resume <session_id>` 接續同一個 Claude session
- **下一步建議**：輸入框下方的 💡 開關（預設關閉）。開啟後，回答完成時會在輸入框以灰字顯示建議接著處理的事項（例如還沒完成或待確認的工作），按 Tab 採用。每次回答會多呼叫一次 Claude Haiku，GPT、Gemini 的對話內容也會送到 Claude；Shell 模式沒有這個功能
- **圖形模式（多 agent）**：最上面選 Claude（預設）或 ChatGPT 當主要 agent（每個對話各自記得），由「中繼」判斷訊息該交給誰，再分派給適合的 agent，並以關係圖即時顯示狀態（見[下方說明](#圖形模式多-agent)）
- **Shell 模式**：直接執行 PowerShell（Windows）或 bash 指令
- **圖片與檔案**：貼上、拖曳或點 📎 上傳（單檔上限 20MB）。圖片會顯示預覽；其他檔案（文件、程式碼、CSV、PDF…）以檔案卡片顯示，Claude 會依檔案類型讀取。Word 檔（`.docx`；`.doc`、`.rtf`、`.odt` 需要本機裝有 Microsoft Word）上傳時會自動轉出一份 `.txt`，讓 Claude 不需額外權限就能讀取內容。Shell 模式下附件路徑在 `$FILES`，圖片另外在 `$IMAGES`
- **可調整**：權限模式、模型
- **對話描述（skill）**：在對話列表的 ✎ 寫下這個對話的目的、步驟與格式，之後每則訊息都會附上（CLI 模式與圖形模式有效）
- **每個對話有自己的工作目錄**：右上角「對話目錄」或對話列表的 ✎ 可以修改，目錄不存在會先詢問是否建立；還沒開始對話時，那一欄是新對話的「預設目錄」
- **對話紀錄存在伺服器端**（`history/`），換瀏覽器、換裝置都看得到
- **多個對話可以同時執行**：一個對話還在跑時，可以切到別的對話繼續送出，最多同時 5 個（包含助理）。每個對話各自保留還沒送出的文字與附件（重新整理頁面會清空）
- 可隨時停止執行中的指令（會結束整個行程樹），只會停止目前顯示的對話
- 支援深色模式
- **主題標籤**：新對話畫面可點選主題（LAN、LED、AVSystem…），自動在訊息前加上 `[主題]`
- **助理**：把 email、天氣、JIRA issue 等資訊整理成今日摘要（見[下方說明](#助理今日摘要)）
- **用量**：右側 🧰 工具面板跟著目前選的 AI 顯示額度，選 Claude 是 `/usage`，選 GPT 是 ChatGPT 訂閱的額度（用 API key 時沒有額度可顯示）；開啟面板、切換 AI 與每次執行完會自動更新。⟳ 旁的「審核 AI」按鈕可展開 [AI 討論](#ai-討論)審查者的剩餘額度（Google 沒有提供 Gemini 剩餘額度的查詢，只會顯示說明）

## 架構

後端是單一 Python 行程，負責把網頁的請求轉給本機的 CLI 或 Gemini API，再把結果串流回瀏覽器。

```mermaid
flowchart LR
    UI["瀏覽器<br/>static/index.html"] <-->|"HTTP / SSE"| S["server.py<br/>ThreadingHTTPServer"]
    S --> C["claude -p"]
    S --> OC["openai_codex.py"] --> CX["codex exec"]
    S --> P["providers.py"] --> G["Gemini API"]
    S --> SH["PowerShell / bash"]
    S <--> D[("history/<br/>uploads/")]
```

### 模式與執行方式

| 模式 | 實際執行 |
|---|---|
| CLI 模式：Claude | `claude -p --output-format stream-json` |
| CLI 模式：GPT | `codex exec --json`，由 `openai_codex.py` 轉成跟 Claude 相同的事件格式 |
| 圖形模式 | 先由中繼選出 agent，再各自用 Claude、Codex 或 Gemini 執行 |
| Shell 模式 | Windows 用 `powershell -Command`，其他系統用 `bash -lc` |
| 助理 | `claude -p`，只開放搜尋類工具，沒有預先同意的一律拒絕 |

### 圖形模式的流程

```mermaid
flowchart TD
    M["使用者訊息"] --> R["中繼：只負責選 agent<br/>claude -p --output-format json --max-turns 1"]
    M -->|"在關係圖上直接點選 agent"| A
    R -->|"1～4 個，同時執行"| A["agent（agents.json）<br/>Claude / Codex / Gemini"]
    A -.->|"選用：AI 討論"| T["tools/ai_mcp.py<br/>MCP server"]
    T -.-> V["唯讀審查者<br/>Claude / ChatGPT / Gemini"]
    A --> O["回覆"]
```

- **AI 討論**（虛線）只在這些條件都成立時才會掛上：開關已開啟、只分派給一個 agent、該 agent 的 `discuss` 為 `true`、有審查者可用
- **圖片處理 agent** 跟著主要 agent：Claude 寫 SVG 到 `uploads/`；Codex 用內建生圖工具，`server.py` 再把圖片複製到 `uploads/`

### 一則訊息的流程

1. 網頁送出 `POST /api/chat`；附件已先經由 `/api/upload` 存到 `uploads/`
2. `server.py` 啟動對應的行程，用 SSE 送回事件：`start` → `route_start`、`route`（圖形模式）→ `claude` / `output` / `stderr` → `agent_exit`（圖形模式）→ `exit`
3. 網頁即時顯示，並用 `PUT /api/chats/<id>` 把對話存到 `history/`
4. 按停止時送出 `POST /api/stop`，結束這次執行的所有行程，包含同時執行的其他 agent

### 設計重點

- **對話記憶**：Claude 用 `--resume`、Codex 用 `resume` 接續自己的 session；Gemini 沒有 session，由網頁附上先前內容。圖形模式的每個 agent 分開記
- **存檔**：每個對話有版本號（`revision`），版本不符時回 409，避免兩個分頁互相覆蓋；先寫暫存檔再取代，中斷時不會留下寫到一半的檔案
- **安全**：每個請求都檢查 `Host` 與 `Origin`，API 需要存取密碼；ChatGPT 的授權只能在本機設定；API key 不會傳回網頁

## 需求

- Python 3.8+
- [Claude Code](https://docs.anthropic.com/en/docs/claude-code) 已安裝並登入，`claude` 指令在 PATH 中。圖形模式與助理一定需要它；沒有的話只能用 Shell 模式，以及 CLI 模式的 GPT
- 選用：[Codex CLI](https://developers.openai.com/codex/cli)，使用 ChatGPT 時需要
- 選用：Gemini API key，使用 Gemini 時需要

## 啟動

Windows：雙擊 `start.bat`，或

```bash
python server.py
```

然後開啟 <http://127.0.0.1:4041/>

### 參數

| 參數 | 預設 | 說明 |
|---|---|---|
| `--host` | `127.0.0.1` | 綁定位址。`0.0.0.0` 表示開放區網存取 |
| `--port` | `4041` | 連接埠 |
| `--token` | 環境變數 `CLAUDE_GUI_TOKEN` | 存取密碼。沒指定就自動產生並存在 `gui_token.txt`（刪掉檔案重啟就會換一組）。開啟網頁時用 `?token=xxx`，瀏覽器會記住 |
| `--no-token` | 關 | 不使用密碼（不建議） |
| `--allow-host` | 無 | 允許的網域名稱。只接受用 IP、`localhost`、本機名稱連線，其他網域（反向代理等）要加在這裡 |
| `--open` | 關 | 啟動後自動開啟瀏覽器（`start.bat` 會帶上） |
| `--cwd` | 目前目錄 | 預設工作目錄（網頁上也可以改） |

開放區網存取範例：

```bash
python server.py --host 0.0.0.0 --token mysecret
# 開啟 http://<這台電腦的IP>:4041/?token=mysecret
```

## 可攜版 / 打包（Windows）

把 Python 裝進專案目錄，整個資料夾就能直接複製到別台電腦使用：

```powershell
powershell -ExecutionPolicy Bypass -File setup_portable.ps1              # 下載 Python embeddable 到 runtime\python
powershell -ExecutionPolicy Bypass -File setup_portable.ps1 -WithClaude  # 另外把 claude.exe 複製到 runtime\bin (約 380MB)
powershell -ExecutionPolicy Bypass -File pack.ps1                        # 打包成 dist\claude_gui-<日期>.zip
```

- `start.bat` 偵測到 `runtime\` 時會把它放到 PATH 最前面，所以 server 本身、agent 呼叫的 `python tools/...`、`claude` 都會用目錄內的版本
- 打包預設**排除** `workspace/`、`history/`、`uploads/`、API key 檔、`.git`；要連對話紀錄一起帶走加 `-IncludeData`
- 對方電腦仍需登入 Claude Code（帳號資訊在使用者目錄 `~/.claude`，不在專案內）；API key 要另外設定
- 不建議用 PyInstaller：agent 是用 shell 執行 `python tools/*.py`，打包成單一 exe 後就沒有 `python` 可以呼叫

## Docker

在 Linux 容器裡執行，只能存取你掛載進去的資料夾：

1. 在主機（不是容器內）執行 `claude setup-token`，取得 Claude 的登入 token
2. 把 `.env.example` 複製成 `.env`，填入：
   - `CLAUDE_CODE_OAUTH_TOKEN`：上一步的 token
   - `CLAUDE_GUI_TOKEN`：網頁的存取密碼；沒填會自動產生，重建容器就會改變
   - `WORKSPACE_DIR`：要讓 Claude 讀寫的主機資料夾，會掛載成容器裡的 `/workspace`
3. 執行 `docker compose up -d --build`
4. 開啟 `http://127.0.0.1:4041/?token=<密碼>`；沒有設定密碼時，用 `docker compose logs` 看完整網址

- Shell 模式是容器裡的 bash，不能執行 Windows 的程式
- 映像檔沒有安裝 Codex CLI，所以不能使用 ChatGPT
- Gemini 的 key 用 `.env` 的 `GEMINI_API_KEY` 設定
- 預設只有這台電腦連得到；要開放區網請修改 `docker-compose.yml` 的 `ports`，並設定 `CLAUDE_GUI_TOKEN`

## 權限模式

`claude -p` 是非互動模式，無法跳出「是否允許」的確認，所以需要確認的工具會被直接拒絕。請在網頁上方的「權限」選單調整。

Claude 與 GPT 的權限分開記，選單會隨目前執行的 AI 切換；GPT 預設唯讀，它的三個選項見 [ChatGPT](#chatgptapi-或訂閱) 一節。以下是 Claude 的選項：

| 模式 | 效果 |
|---|---|
| `default` | 只能讀檔；改檔、執行指令會被拒 |
| `acceptEdits` | 可以建立和修改檔案 |
| `bypassPermissions` | 全部允許（包含執行任意指令），請小心使用 |
| `plan` | 唯讀，只做規劃 |

想更細地控制，可以在工作目錄建立 `.claude/settings.json`，只放行特定工具：

```json
{
  "permissions": {
    "allow": ["Edit", "Write", "Bash(git status)", "Bash(python:*)"]
  }
}
```

有工具被拒時，回覆最下方會顯示被拒的工具名稱。

## 圖形模式（多 agent）

在模式選單選「圖形模式」，或打開右側 🧰 工具面板的開關：

1. 訊息先交給「中繼」（固定用 Claude），由它選出適合的 agent 並寫交辦說明。預設只選一個；要求多個 agent 一起回答或比較時，會同時分派給多個（最多 4 個）
2. 選中的 agent 同時執行任務，回覆分開顯示，一個失敗不影響其他；關係圖會顯示思考中、使用工具、回覆中、完成、失敗等狀態
3. 關係圖下方會畫出每個參與 agent 的**底層路徑**：它開的 subagent（可多層）、使用的工具與外部模型（Gemini / OpenAI / Codex），以及各自的執行中、完成、失敗狀態
   路徑依模型分頁（Claude / Gemini / ChatGPT），這一輪有用到的才出現
4. Gemini agent 平常不顯示；在訊息裡點名（例如「請 Gemini 回答…」）就會分派過去，並在這個對話顯示分支，可點它繼續對話；開新對話時收回
5. 點關係圖上的 agent 可以直接對它說話，不經過分派；點中繼恢復自動分派
6. 點最上面的 Claude / ChatGPT 切換主要 agent：沒有指定 `provider`、也沒有 `allowed_tools` 的 agent 會跟著換（包含圖片處理）。兩邊的記憶分開，中途切換時看不到對方的內容。權限也分開。自動分派給另一家執行的 agent（例如 GPT 主導時、設定了 `allowed_tools` 而固定用 Claude 的 agent）時，用兩邊較嚴格的權限

每個 agent 在同一則對話裡各自保有記憶，彼此看不到對方的內容。自動分派時每則訊息會多一次 `claude` 呼叫。

中繼會參考最近 3 輪對話（包含直接問 agent 的），所以 agent 問「要用方案 1、2 還是 3」時，可以直接回「3」或「同意」，會交回給提問的 agent。太長的回覆會省略中間；這些內容會送給 Claude，包含 Gemini、ChatGPT agent 的回覆。

agent 定義在 `agents.json`，修改後不用重啟伺服器，重新整理網頁即可：

| 欄位 | 說明 |
|---|---|
| `router.model` | 中繼使用的 Claude 模型 |
| `router.fallback` | 判斷失敗時改用的 agent `id` |
| `agents[].id` | 英數字、`_`、`-`，最多 32 字元 |
| `agents[].name` / `icon` | 顯示名稱與圖示 |
| `agents[].description` | 給中繼判斷用的說明 |
| `agents[].instructions` | 給該 agent 的角色說明 |
| `agents[].provider` | 選填，`gemini` 表示由 Gemini 直接執行（純聊天，沒有工具）；`openai` 表示由 ChatGPT 透過 Codex CLI 執行；不填就是 Claude |
| `agents[].discuss` | 選填，`true` 表示動手前先請其他 AI 審查方案（對有指定 `provider` 為 `gemini`、`openai` 的 agent 無效），見下方「AI 討論」 |
| `agents[].discuss_rounds` | 選填，每個 AI 最多審查幾次（1～5，預設 1），`discuss` 為 `true` 時才有作用 |
| `agents[].model` | 選填，該 agent 專用的模型 |
| `agents[].allowed_tools` | 選填，不需確認就能用的工具，例如 `Bash(python {BASE}/tools/gemini.py:*)`；有設定就固定用 Claude |
| `agents[].images` | 選填，`true` 表示會產生圖片，見「圖片處理 agent」 |

`instructions` 和 `allowed_tools` 裡的 `{BASE}` 會被換成專案目錄。

### AI 討論

主要 agent 主導，動手前先透過 MCP 請其他 AI 審查方案。Claude 主導時可選 ChatGPT、Gemini；GPT 主導時可選 Claude、Gemini：

```
中繼選出 agent → 提出方案（先不改檔）
      → 請其他 AI 審查 → 結果傳回，由主要 agent 決定怎麼修改
      → 還沒同意就修改後再送審（程式開發最多 3 次，其他 agent 只審查一次）
      → 動手並測試 → 回覆附上「討論結果」
```

- **開關**：右上角 MCP 圖示的「💬 AI 討論」，預設開啟。下面可勾選要參與的 AI（預設全部），勾選會記住；尚未設定的無法勾選。沒有 AI 可參與時由主要 agent 自己完成
- **審查模型**：每個審查者旁的選單可各自選模型，會記住，不影響主要 agent 與 Gemini 聊天；沒選就用預設。審查卡片與關係圖的說明會標出模型。選的模型不能用時顯示「無法參與」，不會自動換成別的
- **範圍**：圖形模式中 `discuss` 為 `true` 的 agent（預設是程式開發、文件撰寫、資料分析）。簡單問答與例行操作（如 commit）不會討論；同時分派給多個 agent 時也不討論
- **次數**：每個 AI 分開計算，以一則訊息為單位；已同意、無法參與或到達上限就不再審查，仍不同意時由主要 agent 決定。次數在 `agents.json` 的 `discuss_rounds` 調整；次數越多，花的時間和用量越多
- **底層路徑**：「對話對象」旁的 ⓘ 小圖示，點開可看用了哪些工具與 subagent；平常收起，執行中變黃、有失敗變紅
- **關係圖**：開啟時，會討論的 agent 下方列出審查者：○ 尚未詢問、名稱發亮且虛線轉動為審查中、✓ 同意、✕ 需要修改或不建議、⚠ 無法參與、■ 已停止；結果會沿線傳回主要 agent。滑鼠移上去有文字說明。平常顯示上次的結論
- **權限**：審查者只提供意見，固定唯讀，不受「權限」選單影響，也不載入你另外裝的 MCP 與 hooks。ChatGPT 用唯讀沙箱，可以自己讀對話目錄的檔案；Claude 只有讀檔工具；Gemini 只看得到傳過去的內容
- **費用與隱私**：每次討論會多花 Claude、OpenAI、Google 的用量，時間也較長；方案與相關程式碼會送到 OpenAI 和 Google。常見格式的金鑰會先遮蔽，但不保證完全擋下，機密專案請關閉
- **做法**：`tools/ai_mcp.py` 是本機的 MCP server，每次執行自動掛給 Claude 或 Codex。你在 Claude Code 自己裝的 MCP（GitHub、資料庫…）照常可用

## Gemini 聊天

Gemini 用在「AI 討論」和圖形模式的「✨ Gemini」agent（純聊天，不能改檔或執行指令；可附圖片與文字類檔案）。CLI 模式目前只接 Claude 和 GPT，以前的 Gemini 對話仍可打開續聊。

1. 到 [Google AI Studio](https://aistudio.google.com/apikey) 取得 API key
2. 點右上角的 MCP 圖示，在「🔑 Gemini」貼上 key，驗證成功後會存到 `gemini_key.txt`（明文，已加入 `.gitignore`）。Docker 請改用環境變數 `GEMINI_API_KEY`
3. 要直接問 Gemini：在圖形模式的訊息裡點名 Gemini。使用的模型在 `agents.json` 設定；免費額度以 AI Studio 顯示為準

訊息、附件與同一對話的先前內容會送到 Google，請勿傳送機密資料。

完整步驟與常見問題見 [docs/gemini-setup.md](docs/gemini-setup.md)。

## ChatGPT（API 或訂閱）

CLI 模式的「GPT (Codex)」，以及圖形模式最上面選 ChatGPT 當主要 agent 時，都透過官方 [Codex CLI](https://developers.openai.com/codex/cli) 在對話目錄執行，可以讀檔、改檔。

1. 安裝 Codex CLI：`winget install OpenAI.Codex`，然後重新啟動伺服器
2. 點右上角的 MCP 圖示，在「🤖 ChatGPT」選擇授權方式：
   - **API key**：按用量計費，存到 `openai_key.txt`（明文，已加入 `.gitignore`）；也可以用環境變數 `OPENAI_API_KEY`
   - **ChatGPT 訂閱**：按「登入 ChatGPT」，在瀏覽器完成官方登入
3. 模式選「CLI 模式」，「CLI」選單選「GPT (Codex)」，再選模型

| 網頁上的權限 | Codex 沙箱 |
|---|---|
| 唯讀（預設） | `read-only`：只能讀 |
| 可改檔 | `workspace-write`：可改對話目錄（與系統暫存目錄）的檔案 |
| 全部允許 | `danger-full-access`：沒有限制 |

- 本程式不讀取也不保存 ChatGPT 的登入憑證；要登出請執行 `codex logout`
- 兩種方式不會自動切換。訂閱額度用完只會提示，不會改用 API 計費
- 授權只能在執行伺服器的電腦上設定；訂閱模式也只有這台電腦的瀏覽器可以使用

## 圖片處理 agent

圖形模式裡的「🎨 圖片處理」agent 跟著主要 agent，用目前選的模型自己看圖、生成與修改圖片，不呼叫 Gemini，也不需要 Gemini key。圖片存在 `uploads/` 並直接顯示在對話裡。

| 主要 agent | 生成方式 | 適合 |
|---|---|---|
| Claude | 沒有生圖功能，用程式碼畫成 SVG | 圖示、插畫、示意圖；不能生成寫實照片，也不能替換照片裡的物件 |
| ChatGPT | Codex 內建的生圖工具，存成點陣圖 | 照片、繪圖、修改現有圖片 |

`agents.json` 的 `images: true` 讓 agent 不需確認就能寫入 `uploads/`（Claude），並把 Codex 生成的圖片顯示在對話裡。

## OpenAI 工具 (tools/openai_chat.py)

可在 `agents.json` 自訂 agent 來呼叫的小工具，用 OpenAI API 詢問 GPT、看圖或生成圖片。內建的 agent 不使用它。

1. 把 OpenAI API key 存成專案根目錄的 `openai_key.txt`（已加入 `.gitignore`），或設定環境變數 `OPENAI_API_KEY` 後重新啟動伺服器
2. 換模型：設定環境變數 `OPENAI_TEXT_MODEL`（預設 `gpt-5-mini`）或 `OPENAI_IMAGE_MODEL`（預設 `gpt-image-1`）

> 使用這些功能時，問題和附上的圖片會送到 Google 或 OpenAI 的伺服器，請勿傳送機密資料。

## 助理（今日摘要）

按右側 🧰 工具面板的「今日摘要」，會依你寫的內容（email、天氣、JIRA issue…）整理好顯示在彈出視窗。每個主題（輸出的 `##` 標題）一個分類標籤，每天第一次打開會自動整理。

- 只有搜尋類工具，不能改檔或執行指令；WebFetch 只允許天氣 API
- Gmail、JIRA 等連接器預設停用。要開放時：
  1. 管理者在一般 Claude Code 的 `/mcp` 檢查連接器，確認工具是唯讀的
  2. 把完整的 `mcp__伺服器__工具` 名稱加入 `server.py` 的 `ASSISTANT_READONLY` 集合，再重啟伺服器
  3. 使用者在 claude.ai 授權連接器，並在助理設定裡逐項同意

## 資料存放位置

| 資料 | 位置 |
|---|---|
| GUI 對話紀錄 | `history/<chat_id>.json` |
| 助理的設定與上次的摘要 | `history/assistant/assistant.json` |
| 上傳與生成的圖片、檔案 | `uploads/` |
| Claude 的 session（實際上下文） | `~/.claude/projects/<工作目錄>/<session_id>.jsonl` |
| Codex 的 session 與 ChatGPT 登入 | 由 Codex CLI 自己管理 |
| 存取密碼 | `gui_token.txt`（自動產生時） |
| API key | `gemini_key.txt`、`openai_key.txt`（明文） |
| ChatGPT 的授權方式 | `openai_settings.json` |
| 介面設定（模式、權限、模型、新對話的預設目錄）與存取密碼 | 瀏覽器 localStorage |

以上在專案目錄裡的檔案都已列在 `.gitignore`，不會被提交。舊版存在瀏覽器 localStorage 的對話，第一次開啟新版網頁時會自動搬到 `history/`。

## API

| 方法 | 路徑 | 說明 |
|---|---|---|
| GET | `/api/config` | 預設工作目錄、claude 路徑、平台、API 版本、程式更新後是否需要重啟 |
| GET / POST | `/api/assistant` | 助理的設定（`prompt`、`allowed_tools`）與上次的摘要，存在 `history/assistant/` |
| GET | `/api/agents` | agent 清單（讀自 `agents.json`） |
| GET | `/api/models?ai=claude` | 模型清單；`ai` 可以是 `claude` 或 `gpt` |
| GET | `/api/usage?ai=claude` | 用量；`ai` 可以是 `claude`（預設）或 `gpt`，快取 60 秒；`&refresh=1` 強制更新 |
| GET | `/api/gemini` | Gemini 是否已設定 key、可用模型（不會回傳 key） |
| POST | `/api/gemini/key` | 驗證並儲存 Gemini API key；空字串 = 移除 |
| GET | `/api/openai` | ChatGPT 的授權方式與狀態（不會回傳 key 或憑證）；`?refresh=1` 重新檢查登入 |
| POST | `/api/openai/{key,mode,login,cancel}` | 設定 key、切換授權方式、開始 / 取消登入（只限本機） |
| GET | `/api/plugins/search?q=名稱` | 搜尋 plugin；`&refresh=1` 先更新 marketplace |
| GET | `/api/plugins/installed` | 已安裝的 plugin |
| POST | `/api/plugins/{install,uninstall,enable,disable}` | 管理 plugin；安裝前需要確認指令時會回傳 `needs_consent` |
| POST | `/api/suggest` | 傳入 `user`、`reply`，回傳 `text`。沒有合適建議時為空字串 |
| POST | `/api/chat` | 執行一輪對話 / 指令，回傳 SSE 串流 |
| POST | `/api/stop` | 停止執行中的 run |
| POST | `/api/upload` | 上傳圖片或任何檔案（base64 data URL，上限 20MB） |
| GET | `/api/chats` | 對話列表 |
| GET / PUT / DELETE | `/api/chats/<id>` | 讀取 / 儲存 / 刪除對話。建立時省略 revision，更新時在 JSON 帶入讀取時的 revision，刪除用 ?revision=版本號。版本衝突回 409；超過 40 MB 回 413。工具讀到的圖片另存於 uploads/，對話只記路徑及顯示資訊，太長的工具輸入與結果會截短 |
| POST | `/api/chats/<id>/meta` | 修改對話的名稱、描述、工作目錄、選的模型（`title` / `description` / `cwd` / `pick`，只更新有送的欄位，既有對話必須帶 revision，成功後使用回傳的新版本） |
| POST | `/api/cwd` | 檢查目錄是否存在；帶 `create: true` 會建立 |
| GET | `/uploads/<name>` | 讀取上傳的檔案（圖片直接顯示，其他檔案一律以下載方式回傳） |

## 專案結構

```
server.py           後端伺服器（API、執行 CLI、中繼分派、對話存檔）
openai_codex.py     ChatGPT（授權設定、執行 Codex CLI、轉換事件格式）
providers.py        Gemini 聊天（API key、模型清單、串流）
static/index.html   前端介面
agents.json         圖形模式的 agent 定義
tools/ai_mcp.py     AI 討論的 MCP server（請 Claude、ChatGPT、Gemini 審查方案）
tools/gemini.py     呼叫 Gemini（問答、看圖、生圖）；內建的 agent 不使用
tools/openai_chat.py  呼叫 OpenAI（問答、看圖、生圖）
tests/              自動測試
docs/               說明文件與截圖
start.bat           Windows 啟動腳本
setup_portable.ps1  下載可攜版 Python 到 runtime/
pack.ps1            打包成 zip
Dockerfile          Docker 映像檔
docker-compose.yml  Docker 啟動設定
.env.example        Docker 環境變數範本
runtime/            可攜版執行環境（自動建立，不提交）
dist/               打包輸出（自動建立，不提交）
history/            對話紀錄（自動建立，不提交）
uploads/            上傳的圖片與檔案（自動建立，不提交）
```

## 測試

```bash
python -m unittest discover -s tests                       # 全部
python -m unittest discover -s tests -p test_graph.py      # 只跑一個檔案
```

使用模擬的伺服器與 CLI，不需要 API key，也不花額度。`test_ui.py` 會用無頭 Edge 或 Chrome 操作網頁，約需 3 分鐘；找不到瀏覽器時會略過部分測試。

## 其他文件

- [docs/gemini-setup.md](docs/gemini-setup.md)：Gemini 設定步驟與常見問題
- [docs/changes.md](docs/changes.md)：修改清單與待辦
- [docs/test-goals.md](docs/test-goals.md)：測試目標與結果
