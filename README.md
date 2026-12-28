# Claude GUI

類似 claude.ai 的本機網頁介面：在瀏覽器輸入文字或貼上圖片，由這台電腦上的 [Claude Code](https://docs.anthropic.com/en/docs/claude-code) CLI（或 PowerShell / bash）實際執行，並即時串流顯示結果。

- 只用 Python 標準函式庫，**不需要安裝任何套件**
- 前端是單一 HTML 檔，不需要 build

> ⚠️ 這個工具會在你的電腦上**真的執行指令**。網頁一律需要密碼（自動產生），請不要用 `--no-token` 對外開放。

## 畫面

![Claude GUI 主畫面：左側對話列表、中間 Agent 關係圖與對話內容、右側工具面板](docs/assistant.png)

*圖形模式的主畫面，右側已展開 🧰 工具面板*

- **左側**：對話列表，可新增、切換對話
- **中間**：上方是 Agent 關係圖，顯示訊息分派給哪個 agent；下方是對話內容與輸入框
- **右側**：工具面板，包含圖形模式開關、助理（今日摘要）、Claude 用量、Plugin 搜尋與安裝

![助理視窗：上方是重點、Email、天氣、JIRA 分類標籤，下方是今天的重點摘要](docs/assistant2.png)

*按「今日摘要」跳出的助理視窗，每個主題一個分類標籤（圖中為範例資料）*

## 功能

- **Claude 模式**：透過 `claude -p` 對話，即時顯示文字、工具呼叫（可展開看輸入與結果）、花費與耗時
- **斜線指令**：Claude 模式可直接輸入 `/context`、`/cost`、`/model`、skills 等（交給 `claude -p`，不花費額度）；`/plugin`、`/mcp list`、`/doctor` 這類互動式指令會改用對應的 CLI 子指令執行（例如 `/plugin install frontend-design@claude-plugins-official` → `claude plugin install …`）。輸入 `/help` 看完整用法
- **多輪對話**：用 `--resume <session_id>` 接續同一個 Claude session
- **圖形模式（多 agent）**：由「主要 agent」判斷訊息該交給誰，再分派給適合的 agent，並以關係圖即時顯示狀態（見[下方說明](#圖形模式多-agent)）
- **Shell 模式**：直接執行 PowerShell（Windows）或 bash 指令
- **圖片與檔案**：貼上、拖曳或點 📎 上傳（單檔上限 20MB）。圖片會顯示預覽；其他檔案（文件、程式碼、CSV、PDF…）以檔案卡片顯示，Claude 會依檔案類型讀取。Word 檔（`.docx`；`.doc`、`.rtf`、`.odt` 需要本機裝有 Microsoft Word）上傳時會自動轉出一份 `.txt`，讓 Claude 不需額外權限就能讀取內容。Shell 模式下附件路徑在 `$FILES`，圖片另外在 `$IMAGES`
- **可調整**：權限模式、模型
- **每個對話有自己的工作目錄**：右上角「對話目錄」或對話列表的 ✎ 可以修改，目錄不存在會先詢問是否建立；還沒開始對話時，那一欄是新對話的「預設目錄」
- **對話紀錄存在伺服器端**（`history/`），換瀏覽器、換裝置都看得到
- 可隨時停止執行中的指令（會結束整個行程樹）
- 支援深色模式
- **主題標籤**：新對話畫面可點選主題（LAN、LED、AVSystem…），自動在訊息前加上 `[主題]`
- **助理**：右側 🧰 工具面板的「今日摘要」，依你寫的內容（email、天氣、JIRA issue…）整理好顯示在彈出視窗，每個主題（輸出的 `##` 標題）一個分類標籤；每天第一次打開會自動整理。只有搜尋類工具，連接器的工具要逐一同意才會使用；email、JIRA 要先在 claude.ai 授權連接器
- **Claude 用量**：右側 🧰 工具面板顯示 `/usage` 的額度（目前工作階段、本週），開啟面板與每次執行完會自動更新

## 需求

- Python 3.8+
- [Claude Code](https://docs.anthropic.com/en/docs/claude-code) 已安裝並登入，`claude` 指令在 PATH 中（沒有的話只能使用 Shell 模式）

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
- 打包預設**排除** `history/`、`uploads/`、API key 檔、`.git`；要連對話紀錄一起帶走加 `-IncludeData`
- 對方電腦仍需登入 Claude Code（帳號資訊在使用者目錄 `~/.claude`，不在專案內）；API key 要另外設定
- 不建議用 PyInstaller：agent 是用 shell 執行 `python tools/*.py`，打包成單一 exe 後就沒有 `python` 可以呼叫

## 權限模式

`claude -p` 是非互動模式，無法跳出「是否允許」的確認，所以需要確認的工具會被直接拒絕。請在網頁上方的「權限」選單調整：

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

1. 訊息先交給「主要 agent」，由它選出最適合的 agent 並寫一句交辦說明
2. 選中的 agent 執行任務，關係圖會顯示思考中、使用工具、回覆中等狀態
3. 點關係圖上的 agent 可以直接對它說話，不經過分派；點主要 agent 恢復自動分派

每個 agent 在同一則對話裡各自保有記憶，彼此看不到對方的內容。自動分派時每則訊息會多一次 `claude` 呼叫。

agent 定義在 `agents.json`，修改後不用重啟伺服器，重新整理網頁即可：

| 欄位 | 說明 |
|---|---|
| `router.model` | 主要 agent 使用的模型 |
| `router.fallback` | 判斷失敗時改用的 agent `id` |
| `agents[].id` | 英數字、`_`、`-`，最多 32 字元 |
| `agents[].name` / `icon` | 顯示名稱與圖示 |
| `agents[].description` | 給主要 agent 判斷用的說明 |
| `agents[].instructions` | 給該 agent 的角色說明 |
| `agents[].model` | 選填，該 agent 專用的模型 |
| `agents[].allowed_tools` | 選填，不需確認就能用的工具，例如只放行 `python {BASE}/tools/gemini.py` |

`instructions` 和 `allowed_tools` 裡的 `{BASE}` 會被換成專案目錄。

## 圖片處理 agent (Gemini)

圖形模式裡的「🎨 圖片處理」agent 會透過 `tools/gemini.py` 呼叫 Google Gemini 來生成圖片、修改圖片或看圖回答問題，生成的圖片存在 `uploads/` 並直接顯示在對話裡。

1. 到 [Google AI Studio](https://aistudio.google.com/apikey) 取得 API key
2. 把 key 存成專案根目錄的 `gemini_key.txt`（已加入 `.gitignore`），或設定環境變數 `GEMINI_API_KEY` 後重新啟動伺服器
3. 換模型：設定環境變數 `GEMINI_IMAGE_MODEL`（預設 `gemini-3.1-flash-image`）或 `GEMINI_TEXT_MODEL`（預設 `gemini-3.5-flash-lite`）

## ChatGPT agent (OpenAI)

「🤖 ChatGPT」agent 會透過 `tools/openai_chat.py` 呼叫 OpenAI API，用來詢問 GPT、看圖或生成圖片。

1. 把 OpenAI API key 存成專案根目錄的 `openai_key.txt`（已加入 `.gitignore`），或設定環境變數 `OPENAI_API_KEY` 後重新啟動伺服器
2. 換模型：設定環境變數 `OPENAI_TEXT_MODEL`（預設 `gpt-5-mini`）或 `OPENAI_IMAGE_MODEL`（預設 `gpt-image-1`）

> 使用這兩個 agent 時，問題和附上的圖片會送到 Google 或 OpenAI 的伺服器，請勿傳送機密資料。

## 資料存放位置

| 資料 | 位置 |
|---|---|
| GUI 對話紀錄 | `history/<chat_id>.json` |
| 上傳的圖片與檔案 | `uploads/` |
| Claude 的 session（實際上下文） | `~/.claude/projects/<工作目錄>/<session_id>.jsonl` |
| 介面設定（模式、權限、模型、新對話的預設目錄） | 瀏覽器 localStorage |

`history/` 和 `uploads/` 已列在 `.gitignore`，不會被提交。舊版存在瀏覽器 localStorage 的對話，第一次開啟新版網頁時會自動搬到 `history/`。

## 架構

```
瀏覽器 (static/index.html)
   │  fetch POST /api/chat          ▲  SSE 串流 (data: {...})
   ▼                                │
server.py  (ThreadingHTTPServer)
   │  subprocess
   ├─ claude -p --output-format stream-json ...   (Claude 模式；圖形模式會先多跑一次主要 agent)
   └─ powershell -Command ... / bash -lc ...       (Shell 模式)
```

### API

| 方法 | 路徑 | 說明 |
|---|---|---|
| GET | `/api/config` | 預設工作目錄、claude 路徑、平台 |
| GET / POST | `/api/assistant` | 助理的設定（`prompt`、`allowed_tools`）與上次的摘要，存在 `history/assistant/` |
| GET | `/api/agents` | agent 清單（讀自 `agents.json`） |
| GET | `/api/usage` | Claude 用量，快取 60 秒；`?refresh=1` 強制更新 |
| POST | `/api/chat` | 執行一輪對話 / 指令，回傳 SSE 串流 |
| POST | `/api/stop` | 停止執行中的 run |
| POST | `/api/upload` | 上傳圖片或任何檔案（base64 data URL，上限 20MB） |
| GET | `/api/chats` | 對話列表 |
| GET / PUT / DELETE | `/api/chats/<id>` | 讀取 / 儲存 / 刪除對話 |
| POST | `/api/chats/<id>/meta` | 修改對話的名稱、描述、工作目錄（`title` / `description` / `cwd`，只更新有送的欄位） |
| POST | `/api/cwd` | 檢查目錄是否存在；帶 `create: true` 會建立 |
| GET | `/uploads/<name>` | 讀取上傳的檔案（圖片直接顯示，其他檔案一律以下載方式回傳） |

## 專案結構

```
server.py           後端伺服器
static/index.html   前端介面
agents.json         圖形模式的 agent 定義
tools/gemini.py     呼叫 Gemini（問答、看圖、生圖）
tools/openai_chat.py  呼叫 OpenAI（問答、看圖、生圖）
start.bat           Windows 啟動腳本
setup_portable.ps1  下載可攜版 Python 到 runtime/
pack.ps1            打包成 zip
runtime/            可攜版執行環境（自動建立，不提交）
dist/               打包輸出（自動建立，不提交）
history/            對話紀錄（自動建立，不提交）
uploads/            上傳的圖片與檔案（自動建立，不提交）
```
