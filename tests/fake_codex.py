"""測試用的假 Codex CLI。登入狀態放在環境變數 FAKE_CODEX_HOME 的 login 檔"""
import json
import os
import sys
import time

args, home = sys.argv[1:], os.environ["FAKE_CODEX_HOME"]
login = os.path.join(home, "login")


def out(o):
    print(json.dumps(o), flush=True)


if args == ["login", "status"]:
    text = open(login).read() if os.path.exists(login) else ""
    print(text or "Not logged in", file=sys.stderr)
    sys.exit(0 if text else 1)
if args == ["login"]:
    print("open https://auth.openai.com/oauth/authorize?x=1", flush=True)
    for _ in range(100):
        if os.path.exists(os.path.join(home, "approve")):
            with open(login, "w") as f:
                f.write("Logged in using ChatGPT")
            sys.exit(0)
        time.sleep(0.05)
    sys.exit(1)

if args == ["app-server"]:
    for line in sys.stdin:
        d = json.loads(line)
        if d.get("method") == "model/list":
            out({"id": d["id"], "result": {"data": [
                {"id": "gpt-6.1", "displayName": "GPT-6.1 Name", "description": "Our most capable and intuitive model.", "isDefault": True},
                {"id": "gpt-hide", "displayName": "H", "hidden": True}, {"id": "bad id"}, {"id": "gpt-x", "displayName": "GPT X", "description": "NEW"}]}})
        elif d.get("method") == "account/rateLimits/read":
            main = {"limitId": "codex", "primary": {"usedPercent": 12, "windowDurationMins": 300, "resetsAt": 1900000000},
                    "secondary": {"usedPercent": 75, "windowDurationMins": 10080, "resetsAt": None}}
            extra = {"limitId": "x", "limitName": "Extra", "primary": {"usedPercent": 3, "windowDurationMins": 1440}, "secondary": None}
            out({"id": d["id"], "result": {"rateLimits": main, "rateLimitsByLimitId": {"codex": main, "x": extra}, "accountId": "ACCT"}})
        elif "id" in d:
            out({"id": d["id"], "result": {}})
    sys.exit(0)

if args and args[0] in ("mcp", "plugin", "features", "doctor"):
    print("CODEX " + " ".join(args))
    sys.exit(0)

prompt = sys.stdin.buffer.read().decode("utf-8")
with open(os.path.join(home, "calls"), "a", encoding="utf-8") as f:
    f.write(json.dumps({"args": args, "prompt": prompt, "cwd": os.getcwd(), "key": os.environ.get("CODEX_API_KEY"),
                        "openai": os.environ.get("OPENAI_API_KEY")}) + "\n")
n = 2 if "resume" in args else 1
out({"type": "thread.started", "thread_id": "01a2bbce-e203-7e23-987b-b3ead8a54cb8"})
out({"type": "turn.started"})
out({"type": "error", "message": "Reconnecting... 2/5"})
if "SLOW" in prompt:
    time.sleep(20)
if "LIMIT" in prompt:
    out({"type": "turn.failed", "error": {"message": "You've hit your usage limit."}})
    sys.exit(1)
out({"type": "item.completed", "item": {"id": "item_0", "type": "error", "message": "NOISE", "severity": "warning"}})
cmd = {"id": "item_1", "type": "command_execution", "command": "dir", "aggregated_output": "", "status": "in_progress"}
out({"type": "item.started", "item": cmd})
out({"type": "item.completed", "item": dict(cmd, aggregated_output="LISTING", exit_code=1, status="failed")})
out({"type": "item.completed", "item": {"id": "item_2", "type": "file_change", "status": "completed",
                                        "changes": [{"path": "a.txt", "kind": "add"}]}})
out({"type": "item.completed", "item": {"id": "item_3", "type": "agent_message", "text": "GPT-REPLY"}})
out({"type": "turn.completed", "usage": {"input_tokens": 100 * n, "cached_input_tokens": 40 * n, "output_tokens": 10 * n}})
