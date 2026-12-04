# Claude GUI

類似 claude.ai 的本機網頁介面：在瀏覽器輸入文字或貼上圖片，由這台電腦上的 [Claude Code](https://docs.anthropic.com/en/docs/claude-code) CLI（或 PowerShell / bash）實際執行，並即時串流顯示結果。

- 只用 Python 標準函式庫，**不需要安裝任何套件**
- 前端是單一 HTML 檔，不需要 build

> ⚠️ 這個工具會在你的電腦上**真的執行指令**。對外開放時務必設定 `--token`。

## 功能

- **Claude 模式**：透過 `claude -p` 對話，即時顯示文字、工具呼叫（可展開看輸入與結果）、花費與耗時
- **多輪對話**：用 `--resume <session_id>` 接續同一個 Claude session
- **Shell 模式**：直接執行 PowerShell（Windows）或 bash 指令
- **圖片**：貼上、拖曳或點 📎 上傳，Claude 會用 Read 工具讀取圖片
- **可調整**：權限模式、模型、工作目錄
- **對話紀錄存在伺服器端**（`history/`），換瀏覽器、換裝置都看得到
- 可隨時停止執行中的指令（會結束整個行程樹）
- 支援深色模式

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
| `--token` | 環境變數 `CLAUDE_GUI_TOKEN` | 存取密碼。開啟網頁時用 `?token=xxx` |
| `--cwd` | 目前目錄 | 預設工作目錄（網頁上也可以改） |

開放區網存取範例：

```bash
python server.py --host 0.0.0.0 --token mysecret
# 開啟 http://<這台電腦的IP>:4041/?token=mysecret
```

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

## 資料存放位置

| 資料 | 位置 |
|---|---|
| GUI 對話紀錄 | `history/<chat_id>.json` |
| 上傳的圖片 | `uploads/` |
| Claude 的 session（實際上下文） | `~/.claude/projects/<工作目錄>/<session_id>.jsonl` |
| 介面設定（模式、權限、模型、目錄） | 瀏覽器 localStorage |

`history/` 和 `uploads/` 已列在 `.gitignore`，不會被提交。舊版存在瀏覽器 localStorage 的對話，第一次開啟新版網頁時會自動搬到 `history/`。

## 架構

```
瀏覽器 (static/index.html)
   │  fetch POST /api/chat          ▲  SSE 串流 (data: {...})
   ▼                                │
server.py  (ThreadingHTTPServer)
   │  subprocess
   ├─ claude -p --output-format stream-json ...   (Claude 模式)
   └─ powershell -Command ... / bash -lc ...       (Shell 模式)
```

### API

| 方法 | 路徑 | 說明 |
|---|---|---|
| GET | `/api/config` | 預設工作目錄、claude 路徑、平台 |
| POST | `/api/chat` | 執行一輪對話 / 指令，回傳 SSE 串流 |
| POST | `/api/stop` | 停止執行中的 run |
| POST | `/api/upload` | 上傳圖片（base64 data URL，上限 20MB） |
| GET | `/api/chats` | 對話列表 |
| GET / PUT / DELETE | `/api/chats/<id>` | 讀取 / 儲存 / 刪除對話 |
| GET | `/uploads/<name>` | 讀取上傳的圖片 |

## 專案結構

```
server.py           後端伺服器
static/index.html   前端介面
start.bat           Windows 啟動腳本
history/            對話紀錄（自動建立，不提交）
uploads/            上傳的圖片（自動建立，不提交）
```
