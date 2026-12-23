# -*- coding: utf-8 -*-
"""在工作任务（豆包工作 / 本地电脑 / DeepSeek）里发一条消息。
用法：python sendwork.py "消息内容"
与 send.py 的区别：工作任务页是 ProseMirror 编辑器，可能没有 chat_input_send_button，
所以插入文字后先找可见且可用的发送按钮，没有就按 Enter 提交；提交后核对草稿已清空。
"""
import json, sys, time, os

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools"))
from ui import Cdp  # noqa: E402

ED_JS = r"""
(()=>{
  const eds=[...document.querySelectorAll('div[contenteditable="true"]')].filter(e=>e.getClientRects().length);
  const ed=eds[eds.length-1];
  if(!ed) return null;
  ed.focus();
  const r=ed.getBoundingClientRect();
  return JSON.stringify({x:r.x+r.width/2, y:r.y+r.height/2,
    draft:(ed.innerText||'').trim()});
})()
"""

DRAFT_JS = r"""
(()=>{
  const eds=[...document.querySelectorAll('div[contenteditable="true"]')].filter(e=>e.getClientRects().length);
  return eds.length ? (eds[eds.length-1].innerText||'').trim() : '<no-editor>';
})()
"""


def _key(c, t, key, code, vk):
    c.call("Input.dispatchKeyEvent", {"type": t, "key": key, "code": code,
                                       "windowsVirtualKeyCode": vk,
                                       "nativeVirtualKeyCode": vk})


def send_work(c, msg):
    ed = json.loads(c.ev(ED_JS))
    c.click_xy(ed["x"], ed["y"])
    time.sleep(0.25)
    # 清掉输入框里可能残留的草稿
    if ed.get("draft"):
        c.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": "a", "code": "KeyA",
                                          "modifiers": 2, "windowsVirtualKeyCode": 65})
        c.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "a", "code": "KeyA",
                                          "modifiers": 2, "windowsVirtualKeyCode": 65})
        _key(c, "keyDown", "Delete", "Delete", 46)
        _key(c, "keyUp", "Delete", "Delete", 46)
        time.sleep(0.2)
    c.call("Input.insertText", {"text": msg})
    time.sleep(0.5)
    d = c.ev(DRAFT_JS)
    if msg[:10] not in (d or ""):
        return "insert-failed:%r" % ((d or "")[:40],)
    # 有可见且可用的发送按钮就点它，否则回车
    clicked = c.ev(
        "(()=>{const bs=[...document.querySelectorAll('button[data-testid=chat_input_send_button]')]"
        ".filter(b=>b.getClientRects().length && !b.disabled);"
        "if(!bs.length) return 0; bs[bs.length-1].click(); return 1})()")
    how = "button" if clicked else "enter"
    if not clicked:
        _key(c, "keyDown", "Enter", "Enter", 13)
        time.sleep(0.05)
        _key(c, "keyUp", "Enter", "Enter", 13)
    for _ in range(20):
        time.sleep(0.25)
        d2 = c.ev(DRAFT_JS)
        if d2 == "" or d2 == "<no-editor>":
            return "clicked:" + how
    return "not-sent(draft-still-there):" + how


if __name__ == "__main__":
    msg = " ".join(sys.argv[1:])
    if not msg:
        raise SystemExit("usage: python sendwork.py <message>")
    c = Cdp()
    try:
        print("send:", send_work(c, msg))
    finally:
        c.close()
