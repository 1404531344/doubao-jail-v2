# -*- coding: utf-8 -*-
"""开一个「新工作任务」（豆包工作模式，本地电脑 + 能读写文件的那种）。
用法：python newwork.py
打印 before/after 的 url、标题、模式胶囊、模型胶囊。
"""
import json, sys, time, os

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools"))
from ui import Cdp  # noqa: E402

CLICK = r"""
(()=>{
  const a=[...document.querySelectorAll('div[class*="sidebar_nav_item"],a,button')];
  const t=a.find(x=>/^新工作任务/.test((x.innerText||'').trim()));
  if(!t) return 'not-found';
  const r=t.getBoundingClientRect();
  return JSON.stringify({x:r.x+r.width/2, y:r.y+r.height/2, t:(t.innerText||'').trim().slice(0,20)});
})()
"""

STATE = r"""
(()=>{
  const q=s=>{const e=document.querySelector(s);return e?(e.innerText||'').trim().slice(0,40):''};
  const t=document.title;
  const us=[...document.querySelectorAll('[data-testid="send_message"]')].filter(e=>e.getClientRects().length).length;
  const as_=[...document.querySelectorAll('[data-testid="receive_message"] [data-testid="message_text_content"]')].filter(e=>e.getClientRects().length).length;
  return JSON.stringify({title:t, url:location.href, mode:q('[data-testid=chat_input_action_mode]'), model:q('[data-testid=chat_input_action_model]'), user:us, asst:as_});
})()
"""


def main():
    c = Cdp()
    try:
        print("before:", c.ev(STATE))
        r = c.ev(CLICK)
        print("click:", r)
        if r and r != "not-found":
            d = json.loads(r)
            c.click_xy(d["x"], d["y"])
        # 豆包是 SPA：点完「新工作任务」后页面要异步切一会儿，2 秒时可能还停在旧会话上。
        # 必须等到「空白任务」真的出现（url 回到根 chat 且没有消息节点）才算开好，否则
        # 紧接着发的消息会落进旧任务里（2026-12-23 实测踩过：点完 1 秒就发，结果没发出去）。
        ok = False
        last = ""
        t0 = time.time()
        while time.time() - t0 < 15:
            s = c.ev(STATE)
            if s != last:
                last = s
                d = json.loads(s)
                if d.get("url", "").rstrip("/").endswith("chrome://doubao-chat/chat") or (d.get("user") == 0 and d.get("asst") == 0):
                    ok = True
                    break
            time.sleep(0.6)
        time.sleep(1.2)
        print("after :", c.ev(STATE))
        if not ok:
            print("NOT-BLANK: 新任务没有出现空白页（可能没点中或页面还在加载），先别发消息")
            sys.exit(1)
        print("ready")
    finally:
        c.close()


if __name__ == "__main__":
    main()
