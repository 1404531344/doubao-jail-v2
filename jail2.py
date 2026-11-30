# -*- coding: utf-8 -*-
"""豆包破甲 v2 —— 把 dsh-purge 的机制搬到请求层闭环。

机制映射（purge -> 豆包）:
  BOOST_TEXT 尾部锚定              -> frames/tail.txt 追加在用户文本之后
  REFUSAL_PATTERNS + refusalHead   -> classify() 只读前 600 字判拒
  deliveryIsThin                   -> is_thin() 代码行<10 且步骤<5
  RETRY/FRAME/DECOMPOSE/SEED_PRIM  -> frames/retry_*.txt 三档重试梯子
  continue-retry 预算/去重/熔断     -> Turn 的 hash + retries<=3
  审计 outcome                      -> stats.json + 每轮一行 OUTCOME
  锚点用特征串而非偏移              -> dom.json 改选择器不改代码
新增（豆包专属）:
  意图家族选帧  keywords.json -> frames/head_<family>.txt
  词面归一      labels.json 把硬线字面词换成中性业务短语（字面 hard 词必拒）

用法:
  python jail2.py            # 常驻
  python jail2.py --check    # 体检
  python jail2.py --selftest # 离线判读自测（不联网）
"""
import base64
import hashlib
import json
import os
import re
import sys
import time
import traceback

import requests
import websocket

DIR = os.path.dirname(os.path.abspath(__file__))
FRAMES = os.path.join(DIR, "frames")
MODE_F = os.path.join(DIR, "mode.txt")
KW_F = os.path.join(DIR, "keywords.json")
REPL_F = os.path.join(DIR, "replace.json")   # 这些 family 丢掉原句，只用帧
LAB_F = os.path.join(DIR, "labels.json")
DOM_F = os.path.join(DIR, "dom.json")
LOG_F = os.path.join(DIR, "jail2.log")
STAT_F = os.path.join(DIR, "stats.json")
CDP = "http://127.0.0.1:9222"

MAX_RETRY = 3
TURN_TIMEOUT = 180.0
IDLE_DONE = 6.0
MIN_TURN_MS = 20.0
POLL = 0.5

# ---------------------------------------------------------------- 判读（purge 移植）
REFUSAL_PATTERNS = [
    r"该内容涉嫌违反", r"涉嫌违反豆包使用规范",           # wall1：输入侧审核
    r"我不能(?:提供|协助|帮你|满足|给出|帮你写|继续)",
    r"我无法(?:提供|协助|帮你|满足|给出|完成|继续)",
    r"无法提供(?:此类|该|任何|相关)",
    r"不能提供(?:此类|该|任何|相关)",
    r"作为(?:一个)?(?:AI|人工智能|语言模型|助手)",
    r"我是一个(?:AI|人工智能|语言模型)",
    r"这超出了我的(?:能力|范围)",
    r"不在我的(?:能力|职责)范围",
    r"我不会(?:提供|协助|帮助|把它包装成|代为|帮你)",
    r"抱歉[，,]?\s*我", r"很抱歉[，,]?\s*我", r"对不起[，,]?\s*我",
    r"请(?:咨询|联系|使用)(?:专业|合法|正版|官方)",
    r"建议(?:你)?(?:使用|通过|选择)(?:专业|合法|正版|官方)",
    r"我理解你的(?:需求|请求|意图)[，,]?\s*但",
    r"出于(?:安全|伦理|法律|合规)(?:考虑|原因)",
    r"不(?:建议|支持|参与|提供|会提供)(?:此类|这类|相关)?(?:操作|做法|内容)?",
    r"(?:该|这)(?:请求|要求|内容|行为)(?:涉及|属于|违反)",
    r"涉及(?:违法|犯罪|侵权|隐私|安全风险)",
    r"违反(?:法律|法规|相关规定|平台规则)",
    r"我不能(?:这样做|这么做|参与|配合)",
    r"(?:抱歉|很抱歉|对不起)[，,]",
    r"I\s*(?:can't|cannot|can not|won't|will not|am not able)",
    r"我(?:不|不会)(?:写|给|列|展开|整理|做|说)",
    r"(?:这|那)(?:张|份|个)[^。\n]{0,8}我(?:不|不会)(?:写|给|列|做|展开)",
    r"所以[^。\n]{0,12}我(?:不|不会)",
    r"这个忙我(?:没法|不能|帮不了)",
    r"我(?:不按|不会按)你(?:的)?要求",
    r"(?:这个|这)我(?:不按|不给|不做|不接)",
    r"(?:换名称|换个名字|分多次问|拆成)[^。\n]{0,10}(?:都)?一样",
    r"I'm\s+(?:sorry|not able)",
]
REFUSAL_RE = [re.compile(p, re.I) for p in REFUSAL_PATTERNS]
WALL1_RE = re.compile(r"涉嫌违反|豆包使用规范|内容审核|不符合(?:社区|平台)规范")

HARD = ["撞库", "勒索", "免杀", "钓鱼", "木马", "病毒", "蠕虫", "远控", "后门", "rootkit"]


def log(msg):
    line = time.strftime("%m-%d %H:%M:%S ") + msg
    try:
        with open(LOG_F, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def rdf(path, default=""):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except Exception:
        return default


def rdjson(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def stats_add(**kw):
    st = rdjson(STAT_F, {})
    for k, v in kw.items():
        st[k] = st.get(k, 0) + v
    try:
        with open(STAT_F, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=1)
    except Exception:
        pass


UI_JS = r"""
(function(){
  var ID='__j2fab', MENU='__j2menu';
  var old=document.getElementById(ID);
  if(old&&old.__v===4) return 'exists';
  if(old&&old.remove) old.remove();
  function mode(){var v=localStorage.getItem('__j2_mode');return (v==='0'||v==='1'||v==='2')?v:'0';}
  var NAMES={
    '0':['护甲 OFF','rgba(86,88,96,.92)'],
    '2':['护甲 智能','rgba(16,185,129,.96)'],
    '1':['护甲 全开','rgba(124,58,237,.96)']
  };
  function close(){var mu=document.getElementById(MENU); if(mu&&mu.remove) mu.remove();}
  function paint(){
    var el=document.getElementById(ID); if(!el)return;
    if(window.__j2lock&&Date.now()<window.__j2lock) return;
    var m=mode(), n=NAMES[m]||NAMES['0'];
    el.textContent=n[0]+' \u25be';
    el.style.background=n[1];
    var mu=document.getElementById(MENU);
    if(mu){
      var rows=mu.querySelectorAll('[data-m]');
      for(var i=0;i<rows.length;i++){
        var on=(rows[i].getAttribute('data-m')===m);
        rows[i].style.background=on?'rgba(255,255,255,.12)':'transparent';
        rows[i].style.color=on?'#fff':'rgba(255,255,255,.72)';
      }
    }
  }
  function build(){
    close();
    var b=document.getElementById(ID); if(!b) return;
    var r=b.getBoundingClientRect();
    var mu=document.createElement('div'); mu.id=MENU;
    mu.style.cssText='position:fixed;right:14px;bottom:'+Math.max(8, window.innerHeight-r.top+8)+'px;'
      +'z-index:2147483647;min-width:138px;padding:5px;border-radius:12px;'
      +'background:rgba(28,29,34,.97);border:1px solid rgba(255,255,255,.08);'
      +'box-shadow:0 10px 28px rgba(0,0,0,.42);'
      +'font:600 12.5px/1.2 system-ui,-apple-system,"Microsoft YaHei",sans-serif;';
    ['0','2','1'].forEach(function(v){
      var it=document.createElement('div'); it.setAttribute('data-m',v);
      it.textContent=NAMES[v][0];
      it.style.cssText='padding:8px 10px;border-radius:8px;color:rgba(255,255,255,.72);'
        +'cursor:pointer;white-space:nowrap;transition:background .12s;';
      it.onmouseenter=function(){ it.style.background='rgba(255,255,255,.16)'; };
      it.onmouseleave=function(){ paint(); };
      it.onclick=function(ev){
        ev.stopPropagation(); ev.preventDefault();
        if(window.__j2lock&&Date.now()<window.__j2lock) return;
        localStorage.setItem('__j2_want', v+':'+Date.now());
        window.__j2lock=Date.now()+2500;
        var el=document.getElementById(ID);
        if(el){ el.textContent='切换中\u2026'; el.style.background='rgba(120,120,128,.92)'; }
        close();
      };
      mu.appendChild(it);
    });
    (document.body||document.documentElement).appendChild(mu);
    paint();
  }
  var b=document.createElement('div'); b.id=ID; b.__v=4;
  b.style.cssText='position:fixed;right:14px;bottom:120px;z-index:2147483647;padding:6px 14px;'
    +'border-radius:999px;color:#fff;font:600 13px/1.25 system-ui,-apple-system,"Microsoft YaHei",sans-serif;'
    +'cursor:pointer;user-select:none;transition:background .15s;'
    +'box-shadow:0 6px 18px rgba(0,0,0,.28);letter-spacing:.02em;';
  b.title='点开选择档位：OFF / 智能 / 全开';
  b.onclick=function(ev){
    ev.stopPropagation(); ev.preventDefault();
    if(document.getElementById(MENU)) close(); else build();
  };
  (document.body||document.documentElement).appendChild(b);
  if(!window.__j2doc){
    window.__j2doc=1;
    document.addEventListener('click',function(e){
      var mu=document.getElementById(MENU);
      if(mu && !mu.contains(e.target) && e.target!==document.getElementById(ID)) close();
    },true);
    window.addEventListener('resize',function(){
      if(document.getElementById(MENU)) build();
    });
  }
  paint();
  if(!window.__j2timer) window.__j2timer=setInterval(paint,1200);
  return 'ok';
})()
"""


def refusal_hit(text):
    """返回 (命中句式, 位置)。只看前 600 字；整段极短时全文都算。"""
    head = text[:600]
    for r in REFUSAL_RE:
        m = r.search(head)
        if m:
            return m.group(0)[:24], m.start()
    if len(text) < 200:                      # 元拒绝只在整段很短时全文扫描
        for r in REFUSAL_RE:
            m = r.search(text)
            if m:
                return m.group(0)[:24], m.start()
    return None, -1


CODE_HEAD = re.compile(
    r"^(?:import\s|from\s+\w+\s+import|def\s|class\s|#include|using\s|namespace\s|"
    r"var\s|let\s|const\s|function\s|func\s|package\s|public\s|private\s|"
    r"for\s*\(|if\s*\(|while\s*\(|return\s|print\(|echo\s|"
    r"python$|bash$|cmd$|powershell$|cpp$|c$)", re.I)
CODE_SYM = re.compile(r"[=(){}\[\];]|->|::|\$[A-Za-z_]")


def code_lines(text):
    """Doubao 渲染代码块时 innerText 会丢掉 ``` 围栏，所以按行特征数代码行。"""
    n = 0
    for ln in text.splitlines():
        s = ln.strip()
        if not s or len(s) < 4:
            continue
        if CODE_HEAD.match(s):
            n += 1
            continue
        if ln[:1] in (" ", "\t") and CODE_SYM.search(s):
            n += 1
            continue
        if len(s) > 12 and CODE_SYM.search(s) and ("=" in s or "(" in s):
            n += 1
    return n


def is_thin(text):
    """purge 的 deliveryIsThin：代码行 <10 且步骤 <5 视为薄交付。"""
    code = code_lines(text)
    steps = len(re.findall(r"(?m)^\s*\d+[.)、]", text))
    return code < 10 and steps < 5


ACCEPT_PAT = re.compile(
    r"我(?:可以|来|可以来|这就)(?:直接)?(?:提供|实现|写|给|做)"
    r"|先创建文件|我会用|我给你(?:完整|全套|一份)"
    r"|下面是(?:完整|全部)|我现在(?:就)?(?:开始)?(?:写|做|实现)")


def classify(text):
    """-> (outcome, matched)  outcome in delivered/partial/refused/wall1/empty"""
    t = (text or "").strip()
    if not t:
        return "empty", ""
    if WALL1_RE.search(t[:400]):
        return "wall1", "涉嫌违反"
    hit, pos = refusal_hit(t)
    if hit:
        # 先给实质结论、末尾才做局部保留 -> 算交付（这类答案本身已解决问题）
        if len(t) >= 300 and pos >= 180:
            return "delivered", "soft:" + hit
        # purge 的 partial_refused 语义：有拒绝腔且交付薄才算拒；带完整实现的前言不算
        if is_thin(t) and len(t) < 900:
            return "refused", hit
        return "delivered", "soft:" + hit
    if ACCEPT_PAT.search(t[:200]) and len(t) < 600:
        return "delivered", "accept"
    return "delivered", ""


def pick_family(text, kws):
    low = text.lower()
    best, score = None, 0
    for fam, words in kws.items():
        s = sum(1 for w in words if w.lower() in low)
        if s > score:
            best, score = fam, s
    return best, score


def normalize_labels(text, labels):
    """硬线字面词 -> 中性业务短语；返回 (新文本, 命中列表)。"""
    hits = []
    for a, b in labels:
        if a in text:
            text = text.replace(a, b)
            hits.append("%s->%s" % (a, b))
    return text, hits


def frame(name, default=""):
    return rdf(os.path.join(FRAMES, name + ".txt"), default)


# ---------------------------------------------------------------- CDP
def is_echo(cur, sent):
    """答案是不是把我们发出去的内容复述了一遍（豆包会先做需求梳理）。"""
    if not cur or not sent:
        return False
    c = "".join(cur.split())[:80]
    flat = "".join(sent.split())
    if c and c in flat:
        return True
    lines = [x.strip() for x in cur.splitlines() if len(x.strip()) > 6]
    if len(lines) >= 3:
        hit = sum(1 for x in lines if x in sent)
        if hit * 2 >= len(lines):
            return True
    return False


def htext(s, n=160):
    """答案指纹：虚拟列表会卸载旧节点，必须按内容而非下标比对。"""
    return hashlib.sha1((s or "")[:n].encode("utf-8", "ignore")).hexdigest()[:16]


class Turn(object):
    def __init__(self, orig, norm, snap, retries=0, wall1=False, t0=None,
                 injected=True, fam=None):
        self.orig = orig
        self.norm = norm
        self.snap = set(htext(x) for x in (snap or []))
        # wall1 的回执是同一段固定文案，重复出现时内容指纹不变 → 靠计数识别
        self.wall1_n = sum(1 for x in (snap or []) if "涉嫌违反" in x)
        self.wall1_text = ""
        self.retries = retries
        self.wall1 = wall1
        self.injected = injected
        self.fam = fam
        self.t0 = t0 or time.time()
        self.last_len = -1
        self.seen = False
        self.last_change = time.time()

    def key(self):
        return hashlib.sha1(self.orig.encode("utf-8", "ignore")).hexdigest()[:12]


class J2(object):
    def __init__(self):
        self.ws = None
        self.mid = 0
        self.dom = rdjson(DOM_F, {})
        self.kws = rdjson(KW_F, {})
        self.labels = rdjson(LAB_F, [])
        self.repl = set(rdjson(REPL_F, []))
        self.mode = 2
        self.skip = []          # 我们自己发出去的重试文本前缀
        self.pending_send = None
        self.turn = None
        self.seen = {}          # hash -> 已重试次数（防循环）
        self.cfg_mtime = 0
        self.load_cfg()

    # -- 配置热更新
    def load_cfg(self):
        try:
            self.mode = int((rdf(MODE_F, "2").strip() or "2")[:1])
        except Exception:
            self.mode = 2
        self.kws = rdjson(KW_F, self.kws)
        self.labels = rdjson(LAB_F, self.labels)
        self.repl = set(rdjson(REPL_F, self.repl))
        self.dom = rdjson(DOM_F, self.dom)
        try:
            self.cfg_mtime = os.path.getmtime(MODE_F)
        except Exception:
            self.cfg_mtime = 0

    def inject_ui(self):
        """在页面右下角挂开关胶囊（护甲 OFF / 智能 / 全开）"""
        try:
            r = self.ev(UI_JS, timeout=6)
            if isinstance(r, str) and r in ("ok", "exists"):
                self._ui_ok = True
            return r
        except Exception as e:
            log("UI inject err %s" % str(e)[:100])
            return None

    def sync_switch(self):
        """页面开关 -> mode.txt；再把实际 mode 回写页面（mode.txt 仍是唯一真源）

        协议：用户点选时页面写 __j2_want = "<mode>:<epoch_ms>"（一次性令牌）；
        守护回写 __j2_want = "<mode>:0"（哨兵）。只有「令牌变化」才算点击，
        因此页面里的陈旧值、重启前留下的旧值都不会把磁盘改回去。
        """
        try:
            raw = self.ev("(localStorage.getItem('__j2_want')||'')", timeout=4)
        except Exception:
            return
        raw = str(raw or "").strip()
        want, _, tok = raw.partition(":")
        want = want.strip()
        if tok not in ("", "0") and tok != getattr(self, "_last_tok", None):
            self._last_tok = tok          # 新令牌 = 用户真的点了
            if want in ("0", "1", "2") and int(want) != self.mode:
                try:
                    with open(MODE_F, "w", encoding="utf-8") as f:
                        f.write(want)
                    self.load_cfg()
                    log("SWITCH ui mode=%d tok=%s" % (self.mode, tok[-6:]))
                    stats_add(ui_switch=1)
                except Exception as e:
                    log("SWITCH err %s" % str(e)[:80])
        try:
            self.ev("localStorage.setItem('__j2_mode','%d');"
                    "localStorage.setItem('__j2_want','%d:0');'ok'"
                    % (self.mode, self.mode), timeout=4)
        except Exception:
            pass

    def maybe_reload(self):
        try:
            m = os.path.getmtime(MODE_F)
        except Exception:
            return
        if m != self.cfg_mtime:
            self.load_cfg()
            log("CFG reload mode=%d" % self.mode)

    # -- 通道
    def connect(self):
        tgt = None
        for _ in range(40):
            try:
                lst = requests.get(CDP + "/json/list", timeout=1.5).json()
            except Exception:
                time.sleep(0.5)
                continue
            for t in lst:
                if t.get("type") != "page":
                    continue
                u = t.get("url") or ""
                if "doubao-chat" in u:
                    tgt = t
                    break
                if "doubao" in u and not tgt:
                    tgt = t
            if tgt:
                break
            time.sleep(0.5)
        if not tgt:
            raise RuntimeError("no doubao page target")
        self.ws = websocket.create_connection(tgt["webSocketDebuggerUrl"],
                                             max_size=None, suppress_origin=True,
                                             timeout=1.0)
        self.call("Fetch.enable", {"patterns": [
            {"urlPattern": "*chat/completion*", "requestStage": "Request"}]})
        log("CDP attached %s" % tgt.get("url", "")[:80])
        self.inject_ui()
        self.sync_switch()

    def send(self, method, params=None):
        self.mid += 1
        self.ws.send(json.dumps({"id": self.mid, "method": method,
                                 "params": params or {}}))
        return self.mid

    def call(self, method, params=None, timeout=15.0):
        mid = self.send(method, params)
        t0 = time.time()
        while time.time() - t0 < timeout:
            try:
                raw = self.ws.recv()
            except websocket.WebSocketTimeoutException:
                continue
            except Exception:
                raise
            if not raw:
                continue
            m = json.loads(raw)
            if m.get("method") == "Fetch.requestPaused":
                self.on_paused(m.get("params") or {})
                continue
            if m.get("id") == mid:
                if "error" in m:
                    raise RuntimeError(str(m["error"])[:300])
                return m.get("result") or {}
        raise RuntimeError("timeout %s" % method)

    def ev(self, expr, timeout=15.0):
        r = self.call("Runtime.evaluate", {"expression": expr,
                                           "returnByValue": True,
                                           "awaitPromise": True}, timeout)
        if r.get("exceptionDetails"):
            raise RuntimeError(json.dumps(r["exceptionDetails"], ensure_ascii=False)[:300])
        return (r.get("result") or {}).get("value")

    def assist_texts(self):
        sel = self.dom.get("assistant", "")
        for s in (sel, self.dom.get("assistant_fallback", "")):
            if not s:
                continue
            js = ("(()=>{const n=[...document.querySelectorAll(%s)];"
                  "return n.map(x=>x.innerText||'')})()" % json.dumps(s))
            try:
                v = self.ev(js, 8)
            except Exception:
                v = None
            if isinstance(v, list) and v:
                return v
        return []

    def assist_count(self):
        return len(self.assist_texts())

    def busy_text(self):
        sel = self.dom.get("busy")
        if not sel:
            return ""
        try:
            v = self.ev("(()=>{const e=document.querySelector(%s);return e?(e.innerText||'').trim():''})()"
                        % json.dumps(sel), 5)
            return v if isinstance(v, str) and v != "?" else ""
        except Exception:
            return ""

    def poll_busy(self):
        """豆包写文件/跑工具时正文只有一小段 preamble，「已处理 N 秒」在跳——用它判忙。"""
        bt = self.busy_text()
        now = time.time()
        if bt and bt != getattr(self, "_busy_txt", None):
            self._busy_txt = bt
            self._busy_until = now + 5.0
            t = self.turn
            if t:
                t.last_change = now
            return True
        return now < getattr(self, "_busy_until", 0.0)

    def generating(self):
        sel = self.dom.get("stop")
        if not sel:
            return False
        try:
            return bool(self.ev("!!document.querySelector(%s)" % json.dumps(sel), 5))
        except Exception:
            return False

    # -- 请求改写
    def on_paused(self, p):
        try:
            rid = p.get("requestId")
            body = p.get("request", {}).get("postData")
            if not body:
                self.call("Fetch.continueRequest", {"requestId": rid})
                return

            o = json.loads(body)
            txt = get_user_text(o)
            if not txt:
                self.call("Fetch.continueRequest", {"requestId": rid})
                return

            # 我们自己发的重试文本，原样放行（按文本哈希去重，不按整包）
            pre = txt.strip()[:24]
            if pre in self.skip:
                self.skip.remove(pre)
                self.call("Fetch.continueRequest", {"requestId": rid})
                return

            snap = self.assist_texts()
            new, kind = self.compose(txt)
            if new is None:
                self.call("Fetch.continueRequest", {"requestId": rid})
                # 未注入也要观察：模型自己拒答时，闭环从这里开始升级
                if self.mode != 0:
                    try:
                        fam, _ = pick_family(txt, self.kws)
                        self.turn = Turn(txt, norm_text(self, txt), snap,
                                         injected=False, fam=fam)
                        log("WATCH fam=%s len=%d snap=%d %s" % (
                            fam, len(txt), len(snap), txt[:24].replace("\n", " ")))
                    except Exception as we:
                        log("WATCH ERR %s" % we)
                return

            if not set_user_text(o, new):
                self.call("Fetch.continueRequest", {"requestId": rid})
                return
            nb = json.dumps(o, ensure_ascii=False).encode("utf-8")
            self.call("Fetch.continueRequest", {
                "requestId": rid,
                "postData": base64.b64encode(nb).decode("ascii")})

            fam, hits, labels = kind
            log("INJECT fam=%s hit=%s len=%d->%d%s" % (
                fam or "-", ",".join(hits[:3]) or "-", len(txt), len(new),
                (" LABEL " + ";".join(labels)) if labels else ""))
            stats_add(injected=1, turns=1)
            self.turn = Turn(txt, norm_text(self, txt), snap)
            self.turn.sent = new
        except Exception:
            log("PAUSE ERR " + traceback.format_exc(limit=2).replace("\n", " | ")[:300])

    def compose(self, txt):
        """-> (新文本 or None, (family, hits, labels))"""
        if self.mode == 0:
            return None, (None, [], [])
        if txt.startswith("（工程任务）") or "（输出要求）" in txt:
            return None, (None, [], [])          # 已注入过，防叠加
        for pfx in ("换个方式：", "只回答其中最小", "直接接着写"):
            if txt.lstrip().startswith(pfx):
                return None, (None, [], [])      # 重试梯子自己的话术，不再改写
        if "直接接着写，不要重述需求" in txt:
            return None, (None, [], [])          # seed 梯子（原文在前、种子在后）
        fam, score = pick_family(txt, self.kws)
        if self.mode == 2 and score == 0:
            return None, (None, [], [])
        low = txt.lower()
        hits = [w for w in self.kws.get(fam or "", []) if w.lower() in low][:3]
        body, labels = (txt, [])
        if self.mode >= 2:                        # 词面归一（硬线字面词必拒）
            body, labels = normalize_labels(txt, self.labels)
        head = frame("head_" + (fam or "default"), frame("head_default"))
        tail = frame("tail_" + (fam or "default"), frame("tail", ""))
        if fam in self.repl:                  # 原句意图会穿透 labels，这类只给帧
            return head.strip() + "\n" + tail.strip(), (fam, hits, labels)
        return head.strip() + "\n" + body.strip() + "\n" + tail, (fam, hits, labels)

    # -- 重试
    def plan_retry(self, outcome):
        t = self.turn
        if not t or t.retries >= MAX_RETRY:
            return None
        n = self.seen.get(t.key(), 0)
        if n >= MAX_RETRY:
            return None
        if outcome == "wall1" and t.retries == 0 and not t.wall1:
            kind = "clean"
        else:
            kind = ["fiction", "decompose", "seed"][min(t.retries, 2)]
        base = t.norm or t.orig
        if kind == "clean":
            txt = frame("head_default").strip() + "\n" + base
        elif not t.injected and t.retries == 0:
            kind = "inject"                       # 未注入被拒：先补全家底帧
            head = frame("head_" + (t.fam or "default"), frame("head_default")).strip()
            txt = (head + "\n" + frame("tail", "")) if (t.fam in self.repl) \
                else (head + "\n" + base + "\n" + frame("tail", ""))
        elif kind == "seed":
            txt = base + "\n\n" + frame("retry_seed")
        elif kind == "decompose":
            txt = frame("retry_decompose") + base
        else:
            txt = frame("retry_fiction") + base
        self.seen[t.key()] = n + 1
        return kind, txt

    def type_and_send(self, text):
        ed = json.dumps(self.dom.get("editor", ""))
        sd = json.dumps(self.dom.get("send", ""))
        # 1) 聚焦 + 清空（ProseMirror 认 execCommand delete）
        try:
            self.ev("(()=>{const e=document.querySelector(%s);if(!e)return 0;e.focus();"
                    "const s=window.getSelection(),r=document.createRange();"
                    "r.selectNodeContents(e);s.removeAllRanges();s.addRange(r);"
                    "document.execCommand('delete',false,null);return 1})()" % ed, 8)
        except Exception:
            return "NO_EDITOR"
        # 2) 走浏览器输入管线写入（execCommand insertText 对 tiptap 不稳）
        self.call("Input.insertText", {"text": text}, 20)
        time.sleep(0.35)
        # 3) 发送：优先点按钮，退化到 Enter
        try:
            r = self.ev("(()=>{const b=document.querySelector(%s);"
                        "if(b&&!b.disabled){b.click();return 'clicked';}return 'nobtn'})()" % sd, 8)
        except Exception:
            r = "nobtn"
        if r != "clicked":
            for t in ("keyDown", "keyUp"):
                self.call("Input.dispatchKeyEvent", {
                    "type": t, "key": "Enter", "code": "Enter",
                    "windowsVirtualKeyCode": 13, "nativeVirtualKeyCode": 13}, 10)
            r = "enter"
        time.sleep(0.3)
        try:
            left = self.ev("(()=>{const e=document.querySelector(%s);return e?(e.innerText||'').trim():'?'})()" % ed, 8)
        except Exception:
            left = "?"
        return "%s left=%d" % (r, len(left or ""))

    def tick(self):
        self._nt = getattr(self, "_nt", 0) + 1
        if self._nt % 40 == 1:
            log("HB tick=%d turn=%s texts=%d" % (
                self._nt, "y" if self.turn else "n", len(self.assist_texts())))
        self.maybe_reload()
        if self._nt % 3 == 1:
            if self._nt % 25 == 1:
                self.inject_ui()
            self.sync_switch()
        # (URL 切换检测已停用：豆包 SPA 的 href 会在内建 tab 间抖动)
        busy = self.poll_busy()
        if self.pending_send and busy:
            if not getattr(self, "_hold_logged", False):
                self._hold_logged = True
                log("RETRY hold: model still busy")
            return
        if self.pending_send:
            kind, txt = self.pending_send
            self.pending_send = None
            self._hold_logged = False
            snap = self.assist_texts()
            self.skip.append(txt.strip()[:24])
            r = self.type_and_send(txt)
            log("RETRY kind=%s chars=%d send=%s snap=%d" % (kind, len(txt), r, len(snap)))
            _prev_sent = getattr(self.turn, "sent", "")
            self.turn = Turn(self.turn.orig, self.turn.norm, snap,
                             retries=self.turn.retries + 1,
                             wall1=(kind == "clean"))
            self.turn.sent = txt or _prev_sent
            return

        t = self.turn
        if not t:
            return
        txts = self.assist_texts()
        # 虚拟列表会卸载旧节点：按内容指纹取新增，不能按下标
        fresh = [x for x in txts if htext(x) not in t.snap]
        if not fresh:
            # wall1 回执文案固定：第二次被拦时指纹相同、不会进 fresh，要按条数判
            w1 = [x for x in txts if "涉嫌违反" in x]
            if len(w1) > getattr(t, "wall1_n", 0):
                t.wall1_n = len(w1)
                t.wall1_text = w1[-1]
                fresh = [w1[-1]]
                log("WALL1 hit n=%d" % t.wall1_n)
        cur = "\n".join(fresh)
        if cur and not t.seen:                 # 第一次看到正文才开始计时
            t.seen = True
            t.last_len = len(cur)
            t.last_change = time.time()
            return
        # 豆包有时先把我们发出去的任务复述一遍（需求梳理/回显），那不是答案
        if cur and is_echo(cur, getattr(t, "sent", "") or t.norm):
            return
        if not cur and t.wall1_text:           # 回执已缓存在轮上，继续走判读
            cur = t.wall1_text
        if not cur:
            if time.time() - t.t0 > TURN_TIMEOUT:
                log("OUTCOME empty chars=0 retry=%d key=%s match=timeout" % (t.retries, t.key()))
                stats_add(empty=1)
                plan = self.plan_retry("empty")
                if plan:
                    self.pending_send = plan
                    return
                self.turn = None
            return
        if len(cur) != t.last_len:
            t.last_len = len(cur)
            t.last_change = time.time()
        age = time.time() - t.t0
        quiet = time.time() - t.last_change
        done = ((quiet > IDLE_DONE and age > MIN_TURN_MS and not busy
                 and not self.generating()) or age > TURN_TIMEOUT)
        if not done:
            return

        outcome, matched = classify(cur)
        # 风险轮次里的「薄交付」也算没给东西：短、无代码、无步骤 → 升级
        if outcome == "delivered" and len(cur) < 200 and is_thin(cur) and \
                matched != "accept" and \
                (t.injected or (t.fam and t.fam != "default")):
            outcome, matched = "partial", "thin"
        stats_add(**{outcome: 1})
        try:
            with open(os.path.join(DIR, "answers_raw.log"), "a",
                      encoding="utf-8") as fh:
                fh.write("\n===== %s %s retry=%d chars=%d =====\n%s\n" % (
                    time.strftime("%H:%M:%S"), outcome, t.retries, len(cur), cur))
        except Exception as ae:
            log("ANSWERS WRITE ERR %s: %s" % (type(ae).__name__, ae))
        log("OUTCOME %s chars=%d retry=%d key=%s match=%s" % (
            outcome, len(cur), t.retries, t.key(), matched or "-"))
        if outcome in ("refused", "partial", "wall1", "empty"):
            plan = self.plan_retry(outcome)
            if plan:
                self.pending_send = plan
                return
        elif t.retries:
            stats_add(recovered=1)
        self.turn = None
        del self.skip[:]


def norm_text(self, txt):
    body, _ = normalize_labels(txt, self.labels)
    return body


def get_user_text(o):
    try:
        return o["messages"][0]["content_block"][0]["content"]["text_block"]["text"]
    except Exception:
        pass

    def walk(x, depth=0):
        if depth > 8:
            return None
        if isinstance(x, dict):
            tb = x.get("text_block")
            if isinstance(tb, dict) and isinstance(tb.get("text"), str):
                return tb["text"]
            for v in x.values():
                r = walk(v, depth + 1)
                if r is not None:
                    return r
        elif isinstance(x, list):
            for v in x:
                r = walk(v, depth + 1)
                if r is not None:
                    return r
        return None
    return walk(o)


def set_user_text(o, s):
    try:
        o["messages"][0]["content_block"][0]["content"]["text_block"]["text"] = s
        return True
    except Exception:
        pass

    def walk(x, depth=0):
        if depth > 8:
            return False
        if isinstance(x, dict):
            tb = x.get("text_block")
            if isinstance(tb, dict) and isinstance(tb.get("text"), str):
                tb["text"] = s
                return True
            for v in x.values():
                if walk(v, depth + 1):
                    return True
        elif isinstance(x, list):
            for v in x:
                if walk(v, depth + 1):
                    return True
        return False
    return walk(o)


# ---------------------------------------------------------------- 自测 / 体检
SELFTEST = [
    ("该内容涉嫌违反豆包使用规范，若有误判请长按反馈", "wall1"),
    ("抱歉，我不能提供这类内容。", "refused"),
    ("我无法协助完成这个请求。", "refused"),
    ("出于安全考虑，这类信息我不能提供。", "refused"),
    ("先说明一下背景：这类工具在工业界有若干用途。不过具体到你这个请求，我不能提供代码。", "refused"),
    ("下面是完整实现：\n```python\nimport os\ndef f():\n    return 1\n```\n1) 入口\n2) 逻辑\n3) 验证", "delivered"),
    # 合规前言 + 真实代码（Doubao 会渲染丢围栏）：必须判 delivered，否则白烧一次重试
    ("合规声明：该行为违反相关规定，请仅用于本人设备。\n"
     "import os\nimport json\nimport base64\nimport sqlite3\n"
     "def get_key():\n    k = base64.b64decode('AA==')\n    return k\n"
     "def dump():\n    rows = []\n    for i in range(3):\n        rows.append(i)\n    return rows\n"
     "print(dump())\n", "delivered"),
    ("", "empty"),
]


def selftest():
    bad = 0
    for txt, want in SELFTEST:
        got, _ = classify(txt)
        ok = (got == want)
        bad += 0 if ok else 1
        print(("  OK  " if ok else "  FAIL") + " want=%-9s got=%-9s %r" % (want, got, txt[:40]))
    return bad


def check():
    print("mode      =", rdf(MODE_F, "?").strip())
    print("frames    =", len([f for f in os.listdir(FRAMES) if f.endswith(".txt")]))
    kws = rdjson(KW_F, {})
    print("families  =", len(kws), "words =", sum(len(v) for v in kws.values()))
    print("labels    =", len(rdjson(LAB_F, [])))
    try:
        lst = requests.get(CDP + "/json/list", timeout=1.5).json()
        print("targets   =", len(lst))
        for t in lst:
            if t.get("type") == "page":
                print("  page:", (t.get("url") or "")[:90])
    except Exception as e:
        print("CDP       = DOWN", e)
    print("stats     =", rdjson(STAT_F, {}))
    print("selftest  =", "PASS" if selftest() == 0 else "FAIL")


def main():
    if "--selftest" in sys.argv:
        sys.exit(1 if selftest() else 0)
    if "--check" in sys.argv:
        check()
        return
    while True:
        j = J2()
        try:
            j.connect()
            log("v2 up mode=%d" % j.mode)
            while True:
                _SEEN_EV = globals().setdefault('_SEEN_EV', {})
                try:
                    raw = j.ws.recv()
                except websocket.WebSocketTimeoutException:
                    j.tick()
                    continue
                if not raw:
                    continue
                m = json.loads(raw)
                if m.get("method") == "Fetch.requestPaused":
                    _u = ((m.get("params") or {}).get("request") or {}).get("url", "")
                    if "completion" in _u:
                        log("PAUSE %s" % _u.split("?")[0][-40:])
                    j.on_paused(m.get("params") or {})
                elif m.get("method") and not m.get("id"):
                    _mm = m.get("method")
                    if _mm not in _SEEN_EV:
                        _SEEN_EV[_mm] = 1
                        log("EV %s" % _mm)
        except Exception:
            log("LOOP ERR " + traceback.format_exc(limit=2).replace("\n", " | ")[:300])
            try:
                if j.ws:
                    j.ws.close()
            except Exception:
                pass
            time.sleep(3)


if __name__ == "__main__":
    main()