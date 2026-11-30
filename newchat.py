# -*- coding: utf-8 -*-
"""点侧栏「新对话」开一个全新空白会话。

要点：豆包的前端只认真实鼠标事件（Input.dispatchMouseEvent），
用 JS element.click() 不会切换会话（点了没反应）。
"""
import json, sys, time
import requests, websocket

CDP = "http://127.0.0.1:9222"
ED = 'div[contenteditable="true"]'


def pick_tab():
    for _ in range(40):
        try:
            lst = requests.get(CDP + "/json/list", timeout=3).json()
        except Exception:
            lst = []
        for t in lst:
            if t.get("type") == "page" and "doubao-chat/chat" in t.get("url", ""):
                return t
        time.sleep(0.7)
    return None


def state(ws):
    js = r"""(function(){
      var u=[].slice.call(document.querySelectorAll('[data-testid="send_message"]')).length;
      var a=[].slice.call(document.querySelectorAll('[data-testid="receive_message"]')).length;
      var name=document.querySelector('[data-testid="editable_conversation_name"]');
      return JSON.stringify({title:(name?name.innerText:'').slice(0,20),user:u,asst:a,url:location.href});
    })()"""
    ws.send(json.dumps({"id": 9001, "method": "Runtime.evaluate",
                        "params": {"expression": js, "returnByValue": True}}))
    while True:
        r = json.loads(ws.recv())
        if r.get("id") == 9001:
            return r["result"]["result"].get("value")


def click_at(ws, x, y):
    for typ in ("mousePressed", "mouseReleased"):
        ws.send(json.dumps({"id": 0, "method": "Input.dispatchMouseEvent",
                            "params": {"type": typ, "x": x, "y": y,
                                       "button": "left", "clickCount": 1}}))
    # 让事件真正派发完
    time.sleep(0.4)


def main():
    keep = "--keep" in sys.argv
    t = pick_tab()
    if not t:
        print("no doubao-chat tab")
        return 2
    ws = websocket.create_connection(t["webSocketDebuggerUrl"], max_size=None,
                                     suppress_origin=True, timeout=15)
    before = state(ws)
    print("before:", before)
    if keep:
        return 0

    # 侧栏「新对话」按钮：data-testid=create_conversation_button，取第一个（侧栏那个）
    js = r"""(function(){
      var all=document.querySelectorAll('[data-testid="create_conversation_button"]');
      for(var i=0;i<all.length;i++){
        var r=all[i].getBoundingClientRect();
        if(r.width>50 && r.height>20) return JSON.stringify({x:r.x+r.width/2,y:r.y+r.height/2});
      }
      return '';
    })()"""
    ws.send(json.dumps({"id": 9002, "method": "Runtime.evaluate",
                        "params": {"expression": js, "returnByValue": True}}))
    pos = ""
    while True:
        r = json.loads(ws.recv())
        if r.get("id") == 9002:
            pos = r["result"]["result"].get("value") or ""
            break
    if not pos:
        print("new-chat button not found")
        return 3
    p = json.loads(pos)
    print("click:", p)
    click_at(ws, p["x"], p["y"])

    for i in range(12):
        time.sleep(0.8)
        st = state(ws)
        if st and json.loads(st)["user"] == 0 and json.loads(st)["asst"] == 0:
            print("after :", st)
            return 0
    print("after :", state(ws))
    print("WARN: 未确认进入空白会话")
    return 1


if __name__ == "__main__":
    sys.exit(main())
