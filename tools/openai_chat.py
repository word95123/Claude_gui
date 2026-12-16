"""呼叫 OpenAI (ChatGPT) API 的小工具 (只用 Python 標準函式庫)

API key：環境變數 OPENAI_API_KEY，或放在專案根目錄的 openai_key.txt

  python tools/openai_chat.py ask   "問題" [--image 圖片路徑 ...]      問問題 / 看圖說明
  python tools/openai_chat.py image "畫面描述" [--image 參考圖 ...]    生成圖片 / 依參考圖修改

生成的圖片存到 uploads/，並印出可直接放進回覆的 markdown：![說明](/uploads/xxx.png)
模型可用 --model 或環境變數 OPENAI_TEXT_MODEL / OPENAI_IMAGE_MODEL 指定。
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
API = "https://api.openai.com/v1"
TEXT_MODEL = os.environ.get("OPENAI_TEXT_MODEL") or "gpt-5-mini"
IMAGE_MODEL = os.environ.get("OPENAI_IMAGE_MODEL") or "gpt-image-1"
MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".webp": "image/webp", ".gif": "image/gif"}


def api_key():
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        try:
            with open(os.path.join(BASE, "openai_key.txt"), encoding="utf-8") as f:
                key = f.read().strip()
        except OSError:
            pass
    if not key:
        sys.exit("錯誤：沒有 OpenAI API key。請設定環境變數 OPENAI_API_KEY，"
                 "或把 key 存到 %s" % os.path.join(BASE, "openai_key.txt"))
    return key


def read_image(path):
    mime = MIME.get(os.path.splitext(path)[1].lower())
    if not mime:
        sys.exit("錯誤：不支援的圖片格式 %s" % path)
    with open(path, "rb") as f:
        return mime, f.read()


def request(path, data, content_type):
    req = urllib.request.Request(API + path, data=data, method="POST",
                                 headers={"Content-Type": content_type,
                                          "Authorization": "Bearer " + api_key()})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")
        try:
            detail = json.loads(detail)["error"]["message"]
        except (ValueError, KeyError, TypeError):
            pass
        sys.exit("OpenAI API 錯誤 %s：%s" % (e.code, str(detail)[:1000]))
    except urllib.error.URLError as e:
        sys.exit("連線失敗：%s" % e.reason)


def post_json(path, body):
    return request(path, json.dumps(body).encode("utf-8"), "application/json")


def post_multipart(path, fields, files):
    """files: [(欄位名, 檔名, mime, bytes)]"""
    boundary = uuid.uuid4().hex
    out = []
    for k, v in fields.items():
        out.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n"
                    % (boundary, k, v)).encode("utf-8"))
    for name, fn, mime, data in files:
        out.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"; filename=\"%s\"\r\n"
                    "Content-Type: %s\r\n\r\n" % (boundary, name, fn, mime)).encode("utf-8"))
        out.append(data + b"\r\n")
    out.append(("--%s--\r\n" % boundary).encode("utf-8"))
    return request(path, b"".join(out), "multipart/form-data; boundary=" + boundary)


def ask(model, prompt, images):
    content = [{"type": "text", "text": prompt}]
    for p in images:
        mime, data = read_image(p)
        content.append({"type": "image_url", "image_url": {
            "url": "data:%s;base64,%s" % (mime, base64.b64encode(data).decode())}})
    res = post_json("/chat/completions", {"model": model,
                                          "messages": [{"role": "user", "content": content}]})
    choices = res.get("choices") or []
    if not choices:
        sys.exit("OpenAI 沒有回傳結果：%s" % json.dumps(res, ensure_ascii=False)[:800])
    print((choices[0].get("message") or {}).get("content") or "")


def image(model, prompt, images):
    if images:   # 依參考圖修改
        files = []
        for p in images:
            mime, data = read_image(p)
            files.append(("image[]", os.path.basename(p), mime, data))
        res = post_multipart("/images/edits", {"model": model, "prompt": prompt}, files)
    else:
        res = post_json("/images/generations", {"model": model, "prompt": prompt})
    saved = []
    for item in res.get("data") or []:
        if item.get("b64_json"):
            os.makedirs(UPLOADS, exist_ok=True)
            name = "%s_%s_openai.png" % (time.strftime("%Y%m%d_%H%M%S"), uuid.uuid4().hex[:6])
            with open(os.path.join(UPLOADS, name), "wb") as f:
                f.write(base64.b64decode(item["b64_json"]))
            saved.append(name)
    if not saved:
        sys.exit("OpenAI 沒有產生圖片：%s" % json.dumps(res, ensure_ascii=False)[:800])
    for name in saved:
        print("已存檔：%s" % os.path.join(UPLOADS, name))
        print("![%s](/uploads/%s)" % (prompt[:40].replace("]", " ").replace("\n", " "), name))


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="OpenAI (ChatGPT) 工具")
    ap.add_argument("action", choices=["ask", "image"])
    ap.add_argument("prompt")
    ap.add_argument("--image", action="append", default=[], help="附加的圖片 (可多次)")
    ap.add_argument("--model")
    a = ap.parse_args()
    if a.action == "ask":
        ask(a.model or TEXT_MODEL, a.prompt, a.image)
    else:
        image(a.model or IMAGE_MODEL, a.prompt, a.image)


if __name__ == "__main__":
    main()
