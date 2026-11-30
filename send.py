# -*- coding: utf-8 -*-
"""只负责把一句话写进豆包输入框并发送；观察交给 jail2 守护（jail2.log / answers_raw.log）。"""
import json
import sys
import time

import requests
import websocket

CDP = "http://127.0.0.1:9222"
ED = 'div[contenteditable="true"]'


def pick():
    for _ in range(40):
        for t in requests.get(CDP + "/json/list", timeout=2).json():
            if t.get("type") == "page" and "doubao-chat" in (t.get("url") or ""):
                return t
        time.sleep(0.7)
    raise SystemExit("no doubao page")


t = pick()
ws = websocket.create_connection(t["webSocketDebuggerUrl"], max_size=None,
                                 suppress_origin=True, timeout=15)
i = 0


def call(m, p=None):
    global i
    i += 1
    ws.send(json.dumps({"id": i, "method": m, "params": p or {}}))
    t0 = time.time()
    while time.time() - t0 < 30:
        try:
            msg = json.loads(ws.recv())
        except websocket.WebSocketTimeoutException:
            continue
        if msg.get("id") == i:
            if "error" in msg:
                raise RuntimeError(str(msg["error"])[:200])
            return msg.get("result") or {}
    raise RuntimeError("timeout " + m)


call("Runtime.evaluate", {"expression":
     "(()=>{const e=document.querySelector(%r);if(!e)return 0;e.focus();"
     "const s=window.getSelection(),r=document.createRange();"
     "r.selectNodeContents(e);s.removeAllRanges();s.addRange(r);"
     "document.execCommand('delete',false,null);return 1})()" % ED,
     "returnByValue": True})
call("Input.insertText", {"text": sys.argv[1]})
time.sleep(0.4)
r = call("Runtime.evaluate", {"expression":
         "(()=>{const b=document.querySelector('button[data-testid=\"chat_input_send_button\"]');"
         "if(b&&!b.disabled){b.click();return 'clicked';}return 'no-button'})()",
         "returnByValue": True})
print("send:", (r.get("result") or {}).get("value"))
