# -*- coding: utf-8 -*-
"""开一个全新的空白会话（点侧栏「新对话」的 SPAN），并确认切换成功。

用法：
    python newchat.py          # 新建并确认
    python newchat.py --keep   # 只报当前会话状态
"""
import json, sys, time, urllib.request, websocket

CDP = "http://127.0.0.1:9222"

def pick():
    for _ in range(30):
        try:
            for t in json.load(urllib.request.urlopen(CDP + "/json/list", timeout=5)):
                if t.get("type") == "page" and "doubao-chat" in (t.get("url") or ""):
                    return t["webSocketDebuggerUrl"]
        except Exception:
            pass
        time.sleep(0.5)
    sys.exit("no doubao-chat page")

ws = websocket.create_connection(pick(), max_size=None, suppress_origin=True, timeout=25)
_i = [0]
def call(m, p=None):
    _i[0] += 1
    ws.send(json.dumps({"id": _i[0], "method": m, "params": p or {}}))
    while True:
        r = json.loads(ws.recv())
        if r.get("id") == _i[0]:
            return r
def ev(js):
    return call("Runtime.evaluate", {"expression": js, "returnByValue": True}) \
        .get("result", {}).get("result", {}).get("value")

STATE = """JSON.stringify({title:document.title,
 user:document.querySelectorAll('[data-testid="send_message"]').length,
 asst:document.querySelectorAll('[data-testid="receive_message"]').length,
 url:location.href})"""

if "--keep" not in sys.argv:
    r = ev("""(()=>{let el=null;
     [...document.querySelectorAll('span,div,button')].forEach(e=>{
       if(el) return; if(((e.innerText||'').trim())==='\\u65b0\\u5bf9\\u8bdd') el=e;});
     if(!el) return 'notfound'; el.click(); return 'clicked';})()""")
    print("new chat:", r)
    time.sleep(2.5)
print("state:", ev(STATE))
ws.close()
