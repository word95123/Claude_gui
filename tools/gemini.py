"""呼叫 Google Gemini API 的小工具 (只用 Python 標準函式庫)

API key：環境變數 GEMINI_API_KEY (或 GOOGLE_API_KEY)，或放在專案根目錄的 gemini_key.txt

  python tools/gemini.py ask   "問題" [--image 圖片路徑 ...]      問知識 / 看圖說明
  python tools/gemini.py image "畫面描述" [--image 參考圖 ...]    生成圖片 / 依參考圖修改

生成的圖片存到 uploads/，並印出可直接放進回覆的 markdown：![說明](/uploads/xxx.png)
模型可用 --model 或環境變數 GEMINI_TEXT_MODEL / GEMINI_IMAGE_MODEL 指定。
"""
import argparse
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UPLOADS = os.path.join(BASE, "uploads")
API = "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent"
TEXT_MODEL = os.environ.get("GEMINI_TEXT_MODEL") or "gemini-3.5-flash-lite"
IMAGE_MODEL = os.environ.get("GEMINI_IMAGE_MODEL") or "gemini-3.1-flash-image"
MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".webp": "image/webp", ".gif": "image/gif", ".bmp": "image/bmp"}
EXT = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}


def api_key():
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not key:
        try:
            with open(os.path.join(BASE, "gemini_key.txt"), encoding="utf-8") as f:
                key = f.read().strip()
        except OSError:
            pass
    if not key:
        sys.exit("錯誤：沒有 Gemini API key。請設定環境變數 GEMINI_API_KEY，"
                 "或把 key 存到 %s" % os.path.join(BASE, "gemini_key.txt"))
    return key


def image_part(path):
    mime = MIME.get(os.path.splitext(path)[1].lower())
    if not mime:
        sys.exit("錯誤：不支援的圖片格式 %s" % path)
    with open(path, "rb") as f:
        return {"inline_data": {"mime_type": mime, "data": base64.b64encode(f.read()).decode()}}


def call(model, parts, want_image):
    body = {"contents": [{"role": "user", "parts": parts}]}
    if want_image:
        body["generationConfig"] = {"responseModalities": ["TEXT", "IMAGE"]}
    req = urllib.request.Request(API % model, data=json.dumps(body).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json", "x-goog-api-key": api_key()})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")
        try:
            detail = json.loads(detail)["error"]["message"]
        except (ValueError, KeyError, TypeError):
            pass
        if e.code == 429 and "limit: 0" in str(detail):
            detail = ("這個模型在免費方案的額度是 0（例如生圖模型），"
                      "需要到 https://aistudio.google.com 為此 API key 的專案啟用付費。\n" + str(detail))
        sys.exit("Gemini API 錯誤 %s：%s" % (e.code, str(detail)[:1000]))
    except urllib.error.URLError as e:
        sys.exit("連線失敗：%s" % e.reason)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Gemini 工具")
    ap.add_argument("action", choices=["ask", "image"])
    ap.add_argument("prompt")
    ap.add_argument("--image", action="append", default=[], help="附加的圖片 (可多次)")
    ap.add_argument("--model")
    a = ap.parse_args()

    want_image = a.action == "image"
    model = a.model or (IMAGE_MODEL if want_image else TEXT_MODEL)
    parts = [{"text": a.prompt}] + [image_part(p) for p in a.image]
    res = call(model, parts, want_image)

    cands = res.get("candidates") or []
    if not cands:
        sys.exit("Gemini 沒有回傳結果：%s" % json.dumps(res.get("promptFeedback") or res, ensure_ascii=False)[:800])
    saved = []
    for p in (cands[0].get("content") or {}).get("parts") or []:
        if p.get("text"):
            print(p["text"])
        data = p.get("inlineData") or p.get("inline_data")
        if data and data.get("data"):
            mime = data.get("mimeType") or data.get("mime_type") or "image/png"
            os.makedirs(UPLOADS, exist_ok=True)
            name = "%s_%s_gemini%s" % (time.strftime("%Y%m%d_%H%M%S"), uuid.uuid4().hex[:6], EXT.get(mime, ".png"))
            with open(os.path.join(UPLOADS, name), "wb") as f:
                f.write(base64.b64decode(data["data"]))
            saved.append(name)
    for name in saved:
        print("\n已存檔：%s" % os.path.join(UPLOADS, name))
        print("![%s](/uploads/%s)" % (a.prompt[:40].replace("]", " ").replace("\n", " "), name))
    if want_image and not saved:
        sys.exit("Gemini 沒有產生圖片 (finishReason=%s)" % cands[0].get("finishReason"))


if __name__ == "__main__":
    main()
