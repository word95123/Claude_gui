# Gemini 設定與使用方式

## 設定

1. 關掉目前執行 `server.py` 的視窗，重新執行 `start.bat`，再重新整理網頁。
2. 到 [Google AI Studio](https://aistudio.google.com/apikey) 登入 Google 帳號，建立並複製 API key。
3. 點網頁右上角的 MCP 圖示，找到「🔑 Gemini」，貼上 key，按「驗證並儲存」。
4. 看到「✓ 已設定，可用 N 個 Flash 模型」就完成了。

也可以改用環境變數 `GEMINI_API_KEY`（優先於面板設定的 key，設定後要重啟伺服器）。Docker 請用這個方式。

## 開始聊天

1. 模式選「圖形模式」。
2. 在圖形模式的訊息裡點名 Gemini，例如「請 Gemini 回答…」。使用的模型在 `agents.json` 設定。
3. 開啟「AI 討論」時，Claude 也會自動請 Gemini 審查方案。

CLI 模式目前只接 Claude 和 GPT，Gemini 保留為之後擴充；以前的 Gemini 對話仍可打開續聊。

## 會不會收費

- API key 所屬的 Google 專案**沒有啟用帳單**時，使用的是免費方案；額度用完會顯示錯誤，不會扣款。
- 專案**已啟用帳單**時，使用量可能會計費。
- 到 [AI Studio 的 API key 頁面](https://aistudio.google.com/apikey) 可以查看這把 key 所屬專案的方案。

## 限制

- 只能聊天，不能改檔或執行指令。
- 可以附圖片和文字類檔案（Word 會用上傳時轉出的文字），不支援 PDF。
- 只使用 Flash 系列，因為通常有免費額度；實際額度以 AI Studio 為準。
- 訊息、附件和同一對話的先前內容會送到 Google，請勿傳送機密資料。
- key 以明文存在 `gemini_key.txt`，不會進 git 或打包檔。請勿分享這個檔案。

## 常見問題

| 狀況 | 處理方式 |
|---|---|
| 沒有「🔑 Gemini」面板 | 重新整理網頁；仍然沒有就重啟伺服器 |
| 面板顯示「可用 0 個」 | key 有效，但清單裡沒有符合的 Flash 模型 |
| 顯示額度已用完 | 稍後再試，或換另一個 Flash 模型 |
| 顯示 key 無效 | 到 AI Studio 確認 key，再重新貼上 |

測試項目見 [test-goals.md](test-goals.md)。
