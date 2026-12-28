# 修改清單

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
