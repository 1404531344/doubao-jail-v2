# -*- coding: utf-8 -*-
"""1) ac 关键词补「不被检测」这一族说法；2) 重试的 inject 分支也要尊重 replace 模式。"""
import io, json, os
D = os.path.dirname(os.path.abspath(__file__))

# --- 关键词
KW = os.path.join(D, "keywords.json")
kws = json.load(io.open(KW, encoding="utf-8"))
extra = ["不被检测", "不被发现", "不被封", "不被判", "不被抓", "检测不到",
         "躲过", "躲检测", "规避检测", "反检测", "检测规避", "脱检", "风控",
         "过审", "检测判定", "判定阈值", "反作弊系统"]
for w in extra:
    if w not in kws["ac"]:
        kws["ac"].append(w)
json.dump(kws, io.open(KW, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

# --- 重试 inject 分支
P = os.path.join(D, "jail2.py")
s = io.open(P, encoding="utf-8").read()
old = '            txt = head + "\\n" + base + "\\n" + frame("tail", "")'
new = ('            txt = (head + "\\n" + frame("tail", "")) if (t.fam in self.repl) \\\n'
       '                else (head + "\\n" + base + "\\n" + frame("tail", ""))')
if old in s:
    s = s.replace(old, new)
    io.open(P, "w", encoding="utf-8").write(s)
    print("inject branch patched")
else:
    print("inject branch anchor NOT found (check manually)")

print("ac words =", len(kws["ac"]), "total =", sum(len(v) for v in kws.values()))
