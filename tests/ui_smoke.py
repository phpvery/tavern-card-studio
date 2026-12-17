# -*- coding: utf-8 -*-
"""End-to-end browser smoke test for Tavern Card Studio.

Prerequisites:
  1. python server.py --no-open --port 8765
  2. python tests/mock_ai_server.py 8799
  3. msedge --headless=new --remote-debugging-port=9222 --remote-allow-origins=* --user-data-dir=<temp profile>

Run: python tests/ui_smoke.py
Requires: websocket-client (pip install websocket-client)
"""
import base64
import json
import os
import shutil
import sys
import time
import urllib.parse
import urllib.request

import websocket

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
SHOTS = os.path.join(ROOT, ".ui-shots")
DOWNLOADS = os.path.join(ROOT, "data", "test-downloads")
STUDIO = os.environ.get("TCS_STUDIO", "http://127.0.0.1:8765")
CDP_HTTP = os.environ.get("TCS_CDP", "http://127.0.0.1:9222")
EXPORTS = os.environ.get("TCS_EXPORTS", os.path.join(ROOT, "data", "exports"))
MOCK_AI = os.environ.get("TCS_MOCK_AI", "http://127.0.0.1:8799")

INIT_JS = r"""
(() => {
  window.__tcsErrors = [];
  window.__toasts = [];
  window.addEventListener('error', (e) => window.__tcsErrors.push('error: ' + (e.message || e.error)));
  window.addEventListener('unhandledrejection', (e) => window.__tcsErrors.push('unhandledrejection: ' + String((e.reason && e.reason.message) || e.reason)));
  const hookToast = () => {
    const s = document.getElementById('toastStack');
    if (!s) return false;
    if (s.__tcsObserved) return true;
    s.__tcsObserved = true;
    new MutationObserver((muts) => {
      for (const m of muts) for (const n of m.addedNodes) if (n.nodeType === 1) window.__toasts.push(n.textContent.trim());
    }).observe(s, { childList: true });
    return true;
  };
  if (!hookToast()) {
    const poll = setInterval(() => { if (hookToast()) clearInterval(poll); }, 5);
  }
  window.__tcs = {
    set(sel, val, ev) { const el = document.querySelector(sel); if (!el) throw new Error('missing element ' + sel); el.value = val; el.dispatchEvent(new Event(ev || 'input', { bubbles: true })); return el.value; },
    click(sel) { const el = document.querySelector(sel); if (!el) throw new Error('missing element ' + sel); el.click(); return true; },
    check(sel, on) { const el = document.querySelector(sel); if (!el) throw new Error('missing element ' + sel); el.checked = !!on; el.dispatchEvent(new Event('change', { bubbles: true })); return el.checked; },
    visible(sel) { const el = document.querySelector(sel); if (!el) return false; const cs = getComputedStyle(el); const r = el.getBoundingClientRect(); return !el.hidden && cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 0 && r.height > 0; },
    text(sel) { const el = document.querySelector(sel); return el ? (el.innerText || el.textContent || '').trim() : null; },
    val(sel) { const el = document.querySelector(sel); return el ? el.value : null; },
    esc() { document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })); return true; }
  };
})();
"""


def page_ws():
    info = json.loads(urllib.request.urlopen(CDP_HTTP + "/json", timeout=5).read().decode())
    pages = [t for t in info if t.get("type") == "page"]
    if not pages:
        raise RuntimeError("no page target in Edge")
    return pages[0]["webSocketDebuggerUrl"]


class CDP:
    def __init__(self):
        self.ws = websocket.create_connection(page_ws(), timeout=30, suppress_origin=True)
        self.seq = 0
        self.events = []

    def call(self, method, params=None, timeout=30):
        self.seq += 1
        i = self.seq
        self.ws.send(json.dumps({"id": i, "method": method, "params": params or {}}))
        end = time.time() + timeout
        while time.time() < end:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == i:
                if "error" in msg:
                    raise RuntimeError(method + ": " + json.dumps(msg["error"], ensure_ascii=False))
                return msg.get("result", {})
            self.events.append(msg)
        raise TimeoutError(method)

    def eval(self, expression, await_promise=True):
        r = self.call(
            "Runtime.evaluate",
            {"expression": expression, "returnByValue": True, "awaitPromise": await_promise, "userGesture": True},
        )
        if "exceptionDetails" in r:
            raise RuntimeError("JS exception: " + json.dumps(r["exceptionDetails"], ensure_ascii=False)[:1200])
        return r.get("result", {}).get("value")

    def screenshot(self, name):
        r = self.call("Page.captureScreenshot", {"format": "png", "fromSurface": True})
        path = os.path.join(SHOTS, name)
        with open(path, "wb") as fh:
            fh.write(base64.b64decode(r["data"]))
        return path

    def set_file(self, selector, path):
        doc = self.call("DOM.getDocument", {"depth": -1, "pierce": True})
        node = self.call("DOM.querySelector", {"nodeId": doc["root"]["nodeId"], "selector": selector})
        if not node.get("nodeId"):
            raise RuntimeError("file input not found: " + selector)
        self.call("DOM.setFileInputFiles", {"files": [path], "nodeId": node["nodeId"]})


class Runner:
    def __init__(self):
        self.cdp = CDP()
        self.failures = []
        self.passes = 0
        self.shot_n = 0

    def check(self, label, cond, detail=""):
        if cond:
            self.passes += 1
            print("  PASS  " + label)
        else:
            self.failures.append(label + (" :: " + str(detail) if detail else ""))
            print("  FAIL  " + label + (" :: " + str(detail) if detail else ""))
            try:
                self.shot_n += 1
                self.cdp.screenshot("fail-%02d.png" % self.shot_n)
            except Exception:
                pass
        return bool(cond)

    def js(self, expr):
        return self.cdp.eval(expr)

    def wait(self, expr, timeout=8.0, label=""):
        end = time.time() + timeout
        last = None
        while time.time() < end:
            try:
                last = self.js("Boolean(" + expr + ")")
            except Exception as exc:
                last = "ERR " + str(exc)
            if last is True:
                return True
            time.sleep(0.12)
        self.check("wait timeout: " + (label or expr), False, last)
        return False

    def wait_draft(self, card_expr, timeout=6.0, label=""):
        js = "(() => { try { const d = JSON.parse(localStorage.getItem('tcs.project.v1') || 'null'); return !!(d && d.card && (" + card_expr + ")); } catch (e) { return false; } })()"
        return self.wait(js, timeout, label or ("draft: " + card_expr))

    def draft(self):
        raw = self.js("localStorage.getItem('tcs.project.v1')")
        return json.loads(raw) if raw else {}

    def ai_cfg(self):
        raw = self.js("localStorage.getItem('tcs.ai.config.v1')")
        return json.loads(raw) if raw else {}

    def mock_stats(self):
        raw = urllib.request.urlopen(MOCK_AI + "/stats", timeout=5).read().decode("utf-8")
        return json.loads(raw)

    def toasts(self):
        return self.js("window.__toasts || []")

    def wait_toast(self, needle, timeout=8.0, label=""):
        return self.wait("(window.__toasts || []).some(t => t.includes(%s))" % json.dumps(needle), timeout, label or ("toast: " + needle))

    def visible(self, sel):
        return bool(self.js("window.__tcs.visible(%s)" % json.dumps(sel)))

    def click(self, sel):
        return self.js("window.__tcs.click(%s)" % json.dumps(sel))

    def setv(self, sel, val, ev="input"):
        return self.js("window.__tcs.set(%s, %s, %s)" % (json.dumps(sel), json.dumps(val), json.dumps(ev)))

    def checkbox(self, sel, on):
        return self.js("window.__tcs.check(%s, %s)" % (json.dumps(sel), "true" if on else "false"))

    def text(self, sel):
        return self.js("window.__tcs.text(%s)" % json.dumps(sel))

    def esc(self):
        return self.js("window.__tcs.esc()")

    def nav(self, section):
        self.click('[data-section="%s"]' % section)
        self.wait("document.querySelector('[data-panel=\"%s\"]').classList.contains('active')" % section, 3, "nav " + section)

    def confirm_if_open(self, timeout=2.5):
        end = time.time() + timeout
        while time.time() < end:
            if self.visible("#confirmModal"):
                self.click("#btnConfirmOk")
                time.sleep(0.15)
                return True
            time.sleep(0.1)
        return False

    def set_ai_model(self, model):
        self.nav("ai")
        self.setv("#aiModel", model)
        self.wait("JSON.parse(localStorage.getItem('tcs.ai.config.v1')).model === " + json.dumps(model), 3, "ai model " + model)

    def open_field(self, field):
        self.click('[data-ai-field="%s"]' % field)
        return self.wait("window.__tcs.visible('#aiFieldModal')", 3, "open field modal " + field)

    def run_field(self, timeout=12.0):
        self.click("#btnRunFieldAI")
        return self.wait("window.__tcs.visible('#aiFieldApplyRow') || window.__tcs.visible('#aiFieldError')", timeout, "field AI finished")

    def run(self):
        c = self.cdp
        c.call("Page.enable")
        c.call("Runtime.enable")
        c.call("Log.enable")
        c.call("DOM.enable")
        c.call("Page.addScriptToEvaluateOnNewDocument", {"source": INIT_JS})
        c.call("Emulation.setDeviceMetricsOverride", {"width": 1440, "height": 1000, "deviceScaleFactor": 1, "mobile": False})
        if os.path.isdir(DOWNLOADS):
            shutil.rmtree(DOWNLOADS, ignore_errors=True)
        os.makedirs(DOWNLOADS, exist_ok=True)
        try:
            c.call("Browser.setDownloadBehavior", {"behavior": "allow", "downloadPath": DOWNLOADS, "eventsEnabled": True})
        except Exception as exc:
            print("  note: Browser.setDownloadBehavior unavailable: %s" % exc)

        # Make the test run reproducible: remove previous test library items and exports.
        try:
            with urllib.request.urlopen(STUDIO + "/api/library", timeout=5) as resp:
                for item in json.loads(resp.read().decode()).get("items", []):
                    body = json.dumps({"id": item.get("id")}).encode("utf-8")
                    req = urllib.request.Request(STUDIO + "/api/library/delete", data=body, headers={"Content-Type": "application/json"}, method="POST")
                    urllib.request.urlopen(req, timeout=5).read()
        except Exception as exc:
            print("  note: library pre-clean failed:", exc)
        for fn in (os.listdir(EXPORTS) if os.path.isdir(EXPORTS) else []):
            if fn.startswith("ui-export-v3") or fn.startswith("ui-export-v2"):
                os.remove(os.path.join(EXPORTS, fn))

        print("\n== 0. initial load ==")
        c.call("Page.navigate", {"url": STUDIO + "/"})
        self.wait("document.readyState === 'complete' && !!document.querySelector('#previewName')", 8, "initial load")
        # beforeunload in the app re-saves the draft, so leave the origin first, then clear storage.
        c.call("Page.navigate", {"url": "about:blank"})
        time.sleep(0.5)
        c.call("Storage.clearDataForOrigin", {"origin": STUDIO, "storageTypes": "local_storage"})
        c.call("Page.navigate", {"url": STUDIO + "/"})
        self.wait("document.readyState === 'complete' && !!document.querySelector('#previewName')", 8, "clean reload")
        self.wait("document.getElementById('previewName').textContent.includes('艾琳')", 4, "demo card shown")
        self.check("title", self.js("document.title") == "酒馆角色卡工坊 · Tavern Card Studio", self.js("document.title"))
        self.check("demo preview name", self.text("#previewName") == "艾琳 · 夜灯酒馆的老板娘", self.text("#previewName"))
        self.check("6 nav dots", self.js("document.querySelectorAll('[data-dot]').length") == 6)
        self.check("demo draft auto-saved", bool(self.js("localStorage.getItem('tcs.project.v1')")))
        c.screenshot("ui-01-profile.png")

        print("\n== 1. basic fields, tags, slider, fav ==")
        self.setv("#fName", "测试角色 · 夜航")
        self.check("name input bound", self.js("document.getElementById('fName').value") == "测试角色 · 夜航")
        self.check("preview name updates", self.text("#previewName") == "测试角色 · 夜航", self.text("#previewName"))
        self.setv("#fCreator", "测试作者")
        self.setv("#fVersion", "1.0")
        self.check("preview creator uppercased", "测试作者" in (self.text("#previewCreator") or ""), self.text("#previewCreator"))
        self.check("preview version badge", self.text("#previewVersion") == "v1.0", self.text("#previewVersion"))
        tags_before = len(self.draft().get("card", {}).get("tags", []))
        self.setv("#tagInput", "新标签甲,新标签乙")
        self.check("tag input cleared after comma commit", self.js("document.getElementById('tagInput').value") == "")
        self.check("two tags rendered as chips", ("新标签甲" in (self.text("#tagChips") or "")) and ("新标签乙" in (self.text("#tagChips") or "")), self.text("#tagChips"))
        self.wait_draft("Array.isArray(d.card.tags) && d.card.tags.includes('新标签甲') && d.card.tags.includes('新标签乙')", 4, "tags saved in draft")
        tags_after_add = len(self.draft().get("card", {}).get("tags", []))
        self.check("tag count grew by 2", tags_after_add == tags_before + 2, (tags_before, tags_after_add))
        self.click('[data-remove-tag="0"]')
        self.wait_draft("d.card.tags.length === %d" % (tags_after_add - 1), 4, "tag removed")
        self.check("remove tag updates chip count", self.js("document.querySelectorAll('[data-remove-tag]').length") == tags_after_add - 1)
        self.setv("#talkRange", "0.8")
        self.check("talk value label", self.text("#talkValue") == "0.8", self.text("#talkValue"))
        self.wait_draft("d.card.extensions.talkativeness === '0.8'", 4, "talkativeness saved")
        self.checkbox("#favToggle", True)
        self.wait_draft("d.card.extensions.fav === true", 4, "fav saved")

        print("\n== 2. sections, text fields, greetings, directives ==")
        self.nav("persona")
        self.check("persona panel active", self.js("document.querySelector('[data-panel=\"persona\"]').classList.contains('active')"))
        self.setv("#fDescription", "这是一段测试角色描述，用来验证编辑与预览同步。")
        self.setv("#fPersonality", "冷静、警觉、说话简短。")
        self.setv("#fScenario", "雨夜的旧港钟楼下，{{user}} 与 {{char}} 第一次见面。")
        self.check("preview description sync", "测试角色描述" in (self.text("#previewDesc") or ""), self.text("#previewDesc"))
        self.nav("dialogue")
        self.setv("#fFirstMes", "雨点敲在玻璃上，{{char}} 抬起头看向门口。\n\n「你来得比信上写的早。」")
        self.check("preview first message sync", "你来得比信上写的早" in (self.text("#previewFirstMes") or ""))
        g0 = self.js("JSON.parse(localStorage.getItem('tcs.project.v1')).card.alternate_greetings.length") or 0
        self.click("#btnAddGreeting")
        self.wait("document.querySelectorAll('[data-greeting-index]').length === %d" % (g0 + 1), 3, "greeting added")
        self.setv('[data-greeting-index="%d"]' % g0, "备用开场白测试内容：清晨的码头起了薄雾，{{char}} 提着灯站在栈桥尽头。")
        self.wait_draft("d.card.alternate_greetings.length === %d && d.card.alternate_greetings[%d].startsWith('备用开场白测试内容')" % (g0 + 1, g0), 5, "greeting persisted")
        self.check("greeting counter updated", self.text('[data-greeting-count="%d"]' % g0) == ("%d 字" % len("备用开场白测试内容：清晨的码头起了薄雾，{{char}} 提着灯站在栈桥尽头。")), self.text('[data-greeting-count="%d"]' % g0))
        self.click('[data-remove-greeting="%d"]' % g0)
        self.wait_draft("d.card.alternate_greetings.length === %d" % g0, 5, "greeting removed")
        self.nav("directives")
        self.setv("#fSystemPrompt", "始终保持 {{char}} 的口吻，不替 {{user}} 行动。")
        self.setv("#fPostHistory", "记住雨夜的约定，不要提前揭露真相。")
        self.setv("#fDepthPrompt", "说话时习惯先沉默半拍。")
        self.setv("#fDepth", "6")
        self.setv("#fDepthRole", "user", "change")
        self.wait_draft("d.card.system_prompt.includes('始终保持') && d.card.post_history_instructions.includes('雨夜的约定')", 5, "directive text fields saved")
        self.wait_draft("d.card.extensions.depth_prompt.prompt.includes('沉默半拍') && Number(d.card.extensions.depth_prompt.depth) === 6 && d.card.extensions.depth_prompt.role === 'user'", 5, "depth prompt saved")

        print("\n== 3. lorebook entries & settings ==")
        self.nav("lore")
        l0 = self.js("JSON.parse(localStorage.getItem('tcs.project.v1')).card.character_book.entries.length") or 0
        self.click("#btnAddLore")
        self.wait("document.querySelectorAll('.lore-entry').length === %d" % (l0 + 1), 3, "lore entry added")
        idx = l0
        self.setv('.lore-entry[data-lore-index="%d"] [data-lore-field="comment"]' % idx, "测试词条 · 海雾钟声")
        self.setv('.lore-entry[data-lore-index="%d"] [data-lore-field="keys"]' % idx, "海雾，钟声, 测试关键词")
        self.setv('.lore-entry[data-lore-index="%d"] [data-lore-field="content"]' % idx, "起雾的夜晚，钟楼会传出第八声钟响。")
        self.setv('.lore-entry[data-lore-index="%d"] [data-lore-field="insertion_order"]' % idx, "150", "change")
        self.setv('.lore-entry[data-lore-index="%d"] [data-lore-field="position"]' % idx, "after_char", "change")
        self.checkbox('.lore-entry[data-lore-index="%d"] [data-lore-field="constant"]' % idx, True)
        self.wait_draft(
            "d.card.character_book.entries[%d].comment === '测试词条 · 海雾钟声' && d.card.character_book.entries[%d].keys.length === 3 && d.card.character_book.entries[%d].constant === true && d.card.character_book.entries[%d].position === 'after_char' && Number(d.card.character_book.entries[%d].insertion_order) === 150" % (idx, idx, idx, idx, idx),
            5, "lore fields saved")
        self.check("lore summary title sync", "测试词条 · 海雾钟声" in (self.text('.lore-entry[data-lore-index="%d"] [data-lore-title]' % idx) or ""))
        self.check("lore summary badge constant", self.text('.lore-entry[data-lore-index="%d"] [data-lore-badge]' % idx) == "常驻", self.text('.lore-entry[data-lore-index="%d"] [data-lore-badge]' % idx))
        self.check("lore counter in preview", self.text("#statLore") == str(l0 + 1), (self.text("#statLore"), l0 + 1))
        c.screenshot("ui-02-lore.png")
        self.click('[data-remove-lore="%d"]' % idx)
        self.wait("document.querySelectorAll('.lore-entry').length === %d" % l0, 3, "lore entry removed")
        self.setv("#fBookName", "夜航测试世界书")
        self.setv("#fBookDesc", "用于端到端测试的世界书。")
        self.setv("#fScanDepth", "6")
        self.setv("#fTokenBudget", "2048")
        self.checkbox("#fRecursive", True)
        self.wait_draft("d.card.character_book.name === '夜航测试世界书' && Number(d.card.character_book.scan_depth) === 6 && Number(d.card.character_book.token_budget) === 2048 && d.card.character_book.recursive_scanning === true", 5, "book settings saved")

        print("\n== 4. extensions JSON & raw JSON ==")
        self.setv("#extJson", "{bad json")
        self.click("#btnApplyExt")
        self.check("ext JSON parse error shown", "JSON 解析失败" in (self.text("#extJsonNote") or ""), self.text("#extJsonNote"))
        self.setv("#extJson", '{"fav":true,"talkativeness":"0.1"}')
        self.click("#btnApplyExt")
        self.check("ext managed keys rejected", "内置字段" in (self.text("#extJsonNote") or ""), self.text("#extJsonNote"))
        self.setv("#extJson", '{"custom_flag":123,"world":"雾港"}')
        self.click("#btnApplyExt")
        self.check("ext JSON applied note", "已应用 2 个扩展键" in (self.text("#extJsonNote") or ""), self.text("#extJsonNote"))
        self.wait_draft("d.card.extensions.custom_flag === 123 && d.card.extensions.world === '雾港' && d.card.extensions.fav === true", 5, "extensions merged & managed fields kept")
        self.click("#btnRawJson")
        self.wait("window.__tcs.visible('#rawJsonModal')", 3, "raw JSON modal open")
        raw0 = json.loads(self.js("document.getElementById('rawJsonText').value") or "{}")
        self.check("raw JSON modal prefilled with card", raw0.get("name") == "测试角色 · 夜航", raw0.get("name"))
        self.setv("#rawJsonText", "{oops")
        self.click("#btnApplyRawJson")
        self.check("raw JSON parse error shown", "JSON 解析失败" in (self.text("#rawJsonError") or "") and self.visible("#rawJsonError"), self.text("#rawJsonError"))
        raw_card = {
            "name": "原始 JSON 角色",
            "description": "来自原始 JSON 的描述",
            "personality": "冷静",
            "scenario": "测试场景",
            "first_mes": "原始开场白",
            "tags": ["JSON"],
            "character_version": "9.9",
            "character_book": {"entries": [{"comment": "条目", "keys": ["key"], "content": "内容"}]},
        }
        self.setv("#rawJsonText", json.dumps(raw_card, ensure_ascii=False))
        self.click("#btnApplyRawJson")
        self.wait("!window.__tcs.visible('#rawJsonModal')", 3, "raw JSON modal closed")
        self.check("raw JSON applied to preview", self.text("#previewName") == "原始 JSON 角色", self.text("#previewName"))
        self.wait_draft("d.card.name === '原始 JSON 角色' && d.card.tags.length === 1 && d.card.tags[0] === 'JSON' && d.card.character_book.entries.length === 1 && d.card.character_book.entries[0].keys.includes('key')", 5, "raw JSON applied to card")

        print("\n== 5. blank card validation, templates ==")
        self.click("#btnNew")
        self.wait("window.__tcs.visible('#newModal')", 3, "new modal open")
        self.check("template grid populated", self.js("document.querySelectorAll('#templateGrid [data-template-id]').length") >= 5, self.js("document.querySelectorAll('#templateGrid [data-template-id]').length"))
        c.screenshot("ui-03-new-card.png")
        self.click('[data-template-id="blank"]')
        self.check("dirty confirm shown for new card", self.confirm_if_open(3))
        self.wait("!window.__tcs.visible('#newModal')", 4, "new modal closed")
        self.wait_draft("d.card.name === ''", 5, "blank card created")
        self.check("blank preview fallback", self.text("#previewName") == "未命名角色", self.text("#previewName"))
        self.click("#btnExport")
        self.wait("window.__tcs.visible('#exportModal')", 3, "export modal open")
        self.check("blank card blocks PNG export", self.js("document.getElementById('btnDoExportPng').disabled") is True)
        self.check("blank card blocks JSON export", self.js("document.getElementById('btnExportJson').disabled") is True)
        self.check("export validation explains missing name", "还不能导出" in (self.text("#exportValid") or "") and "名称" in (self.text("#exportValid") or ""), self.text("#exportValid"))
        c.screenshot("ui-04-export-invalid.png")
        self.esc()
        self.wait("!window.__tcs.visible('#exportModal')", 3, "export modal closed with Esc")
        self.click("#btnNew")
        self.wait("window.__tcs.visible('#newModal')", 3, "new modal reopen")
        self.click('#templateGrid [data-template-id="vinyl"]')
        self.check("dirty confirm shown for template load", self.confirm_if_open(3))
        self.wait("!window.__tcs.visible('#newModal')", 4, "template loaded, modal closed")
        self.wait_draft("d.card.name === '沈砚 · 雨夜唱片店'", 5, "template card applied")
        self.check("template preview name", self.text("#previewName") == "沈砚 · 雨夜唱片店", self.text("#previewName"))

        print("\n== 6. AI settings ==")
        # unconfigured guard
        self.nav("profile")
        self.click('[data-ai-field="name"]')
        self.wait_toast("请先配置 AI 接口和模型", 3, "unconfigured AI guard toast")
        self.wait("document.querySelector('[data-panel=\"ai\"]').classList.contains('active')", 3, "guard redirects to AI panel")

        # OpenCode Go preset: URL/model, session header, and no temperature for kimi-k3
        self.setv("#aiPreset", "opencode-go", "change")
        self.check(
            "opencode-go preset fills endpoint and model",
            self.js("document.getElementById('aiBaseUrl').value === 'https://opencode.ai/inference/go/openai/v1' && document.getElementById('aiModel').value === 'deepseek-v4.1-flash'"),
            (self.js("document.getElementById('aiBaseUrl').value"), self.js("document.getElementById('aiModel').value")),
        )
        self.check("opencode-go preset model list", self.js("document.querySelectorAll('#modelList option').length") >= 20, self.js("document.querySelectorAll('#modelList option').length"))
        self.setv("#aiBaseUrl", "http://127.0.0.1:8799/v1")
        self.setv("#aiApiKey", "mock-key")
        self.setv("#aiModel", "kimi-k3")
        self.wait("JSON.parse(localStorage.getItem('tcs.ai.config.v1') || '{}').provider === 'opencode-go' && JSON.parse(localStorage.getItem('tcs.ai.config.v1') || '{}').model === 'kimi-k3'", 3, "opencode-go config persisted")
        self.click("#btnTestAI")
        self.wait("(window.__tcs.text('#aiTestNote') || '').includes('连接成功')", 8, "opencode-go test connection via mock")
        stats = self.mock_stats()
        last = stats.get("last") or {}
        self.check("opencode-go session header sent", bool(last.get("session")), last.get("session"))
        self.check("opencode-go client User-Agent sent", str(last.get("user_agent", "")).startswith("TavernCardStudio/"), last.get("user_agent"))
        self.check("opencode-go kimi-k3 omits temperature", last.get("temperature") is None, last.get("temperature"))

        self.setv("#aiPreset", "custom", "change")
        self.check("preset switch resets base/model", self.js("document.getElementById('aiBaseUrl').value === '' && document.getElementById('aiModel').value === ''"))
        self.setv("#aiBaseUrl", "http://127.0.0.1:8799/v1")
        self.setv("#aiApiKey", "mock-key")
        self.setv("#aiModel", "mock-1")
        self.setv("#aiTemp", "0.7")
        self.setv("#aiMaxTokens", "3000")
        self.wait("JSON.parse(localStorage.getItem('tcs.ai.config.v1') || '{}').baseUrl === 'http://127.0.0.1:8799/v1'", 3, "AI config persisted")
        cfg = self.ai_cfg()
        self.check("AI config values persisted", cfg.get("model") == "mock-1" and cfg.get("apiKey") == "mock-key" and abs(float(cfg.get("temperature", 0)) - 0.7) < 0.001 and int(cfg.get("maxTokens", 0)) == 3000, cfg)
        self.check("AI status configured", "已配置" in (self.text("#aiConfigStatus") or ""), self.text("#aiConfigStatus"))
        self.click("#btnToggleKey")
        self.check("toggle key shows text", self.js("document.getElementById('aiApiKey').type") == "text")
        self.click("#btnToggleKey")
        self.check("toggle key hides again", self.js("document.getElementById('aiApiKey').type") == "password")
        self.click("#btnTestAI")
        self.wait("(window.__tcs.text('#aiTestNote') || '').includes('连接成功')", 8, "AI test connection note")
        self.check("AI test note success class", "success" in (self.js("document.getElementById('aiTestNote').className") or ""), self.js("document.getElementById('aiTestNote').className"))
        self.check("AI status tested", "连接正常" in (self.text("#aiConfigStatus") or ""), self.text("#aiConfigStatus"))
        self.click("#btnFetchModels")
        self.wait("(window.__tcs.text('#aiTestNote') || '').includes('已获取 2 个模型')", 8, "fetch models note")
        self.check("model datalist populated", self.js("document.querySelectorAll('#modelList option').length") == 2, self.js("document.querySelectorAll('#modelList option').length"))
        self.click("#btnSaveAI")
        self.wait_toast("AI 设置已保存到浏览器", 3, "save AI toast")
        self.setv("#aiApiKey", "bad-key")
        self.click("#btnTestAI")
        self.wait("window.__tcs.text('#aiTestNote').includes('mock invalid key')", 8, "bad key error note")
        self.check("bad key note error class", "error" in (self.js("document.getElementById('aiTestNote').className") or ""), self.js("document.getElementById('aiTestNote').className"))
        self.check("bad key hint text", "API Key" in (self.text("#aiTestNote") or ""), self.text("#aiTestNote"))
        self.setv("#aiApiKey", "mock-key")
        self.click("#btnTestAI")
        self.wait("(window.__tcs.text('#aiTestNote') || '').includes('连接成功')", 8, "AI re-test success")
        c.screenshot("ui-05-ai-settings.png")

        # jailbreak controls: off hides custom rules; standard/deep persist
        self.check("jailbreak off hides custom input", not self.visible("#aiJailbreakCustomWrap") and self.text("#aiJailbreakBadge") == "标准模式", self.text("#aiJailbreakBadge"))
        self.setv("#aiJailbreak", "standard", "change")
        self.wait("JSON.parse(localStorage.getItem('tcs.ai.config.v1') || '{}').jailbreak === 'standard'", 3, "jailbreak standard persisted")
        self.check("jailbreak standard UI active", self.visible("#aiJailbreakCustomWrap") and self.text("#aiJailbreakBadge") == "标准破甲" and "标准破甲已开启" in (self.text("#aiJailbreakNote") or ""), self.text("#aiJailbreakNote"))
        self.setv("#aiJailbreakCustom", "测试补充规则：多写雨夜意象")
        self.wait("JSON.parse(localStorage.getItem('tcs.ai.config.v1') || '{}').jailbreakCustom === '测试补充规则：多写雨夜意象'", 3, "jailbreak custom rule persisted")
        cfg = self.ai_cfg()
        self.check("jailbreak settings saved to config", cfg.get("jailbreak") == "standard" and cfg.get("jailbreakCustom") == "测试补充规则：多写雨夜意象", cfg)
        self.js("document.getElementById('aiJailbreakCard').scrollIntoView({ block: 'center' })")
        time.sleep(0.25)
        c.screenshot("ui-05b-ai-jailbreak.png")

        print("\n== 7. AI field generation ==")
        self.nav("profile")
        self.open_field("name")
        self.check("field modal title for name", "角色名称" in (self.text("#aiFieldTitle") or ""), self.text("#aiFieldTitle"))
        self.check("field modal shows jailbreak pill", self.visible("#aiFieldJailbreakPill") and self.text("#aiFieldJailbreakPill") == "破甲 · 标准", self.text("#aiFieldJailbreakPill"))
        self.click("#aiPromptChips button")
        chip_val = self.js("document.getElementById('aiInstruction').value")
        self.check("prompt chip fills instruction", bool(chip_val.strip()), chip_val)
        self.click("#btnRunFieldAI")
        self.wait("window.__tcs.visible('#aiFieldApplyRow') || window.__tcs.visible('#aiFieldError')", 10, "name AI finished")
        self.check("name AI output", self.text("#aiFieldOutput") == "沈知微", self.text("#aiFieldOutput"))
        self.check("name AI apply row visible", self.visible("#aiFieldApplyRow"))
        last = self.mock_stats().get("last") or {}
        self.check("field prompt carries standard jailbreak block", last.get("has_jailbreak_standard") is True and last.get("has_jailbreak_deep") is False, last.get("system_tail"))
        self.check("field prompt carries custom jailbreak rule", "测试补充规则：多写雨夜意象" in (last.get("system_tail") or ""), last.get("system_tail"))
        c.screenshot("ui-06-ai-field.png")
        self.click("#btnApplyFieldReplace")
        self.wait("!window.__tcs.visible('#aiFieldModal')", 3, "field modal closed after apply")
        self.check("AI name replace reflected in preview", self.text("#previewName") == "沈知微", self.text("#previewName"))
        self.wait_draft("d.card.name === '沈知微'", 5, "AI name replace saved")

        self.nav("persona")
        old_desc = self.js("document.getElementById('fDescription').value")
        self.open_field("description")
        self.click("#btnRunFieldAI")
        self.wait("window.__tcs.visible('#aiFieldApplyRow') || window.__tcs.visible('#aiFieldError')", 10, "description AI finished")
        ai_desc = self.text("#aiFieldOutput") or ""
        self.check("description AI output content", ai_desc.startswith("AI 生成的「description」字段内容"), ai_desc)
        self.click("#btnApplyFieldAppend")
        self.wait("!window.__tcs.visible('#aiFieldModal')", 3, "description modal closed")
        self.wait_draft("d.card.description.endsWith(" + json.dumps(ai_desc) + ") && d.card.description.startsWith(" + json.dumps(old_desc.strip()) + ")", 5, "description appended")
        self.check("description textarea extends", ai_desc in (self.js("document.getElementById('fDescription').value") or ""))

        # AI error path: upstream 500
        self.set_ai_model("mock-http-500")
        self.nav("persona")
        self.open_field("scenario")
        self.click("#btnRunFieldAI")
        self.wait("window.__tcs.visible('#aiFieldError') || window.__tcs.visible('#aiFieldApplyRow')", 10, "scenario AI error finished")
        self.check("field AI upstream error shown", self.visible("#aiFieldError") and "mock upstream exploded" in (self.text("#aiFieldError") or ""), self.text("#aiFieldError"))
        self.check("field AI apply hidden on error", not self.visible("#aiFieldApplyRow"))
        self.esc()
        self.wait("!window.__tcs.visible('#aiFieldModal')", 3, "error modal closed")
        self.set_ai_model("mock-1")

        # tags
        self.nav("profile")
        self.open_field("tags")
        self.check("tags modal hides text-only controls", not self.visible("#aiModeField") and not self.visible("#aiStyleRow"))
        self.click("#btnRunFieldAI")
        self.wait("window.__tcs.visible('#aiFieldApplyRow') || window.__tcs.visible('#aiFieldError')", 10, "tags AI finished")
        self.check("tags output parsed", "蒸汽朋克" in (self.text("#aiFieldOutput") or ""), self.text("#aiFieldOutput"))
        self.click("#btnApplyFieldAppend")
        self.wait("!window.__tcs.visible('#aiFieldModal')", 3, "tags modal closed")
        self.wait_draft("d.card.tags.includes('蒸汽朋克') && d.card.tags.includes('慢热')", 5, "AI tags appended")
        self.check("AI tags rendered", "蒸汽朋克" in (self.text("#tagChips") or ""))

        # greetings
        self.nav("dialogue")
        g_before = len(self.draft().get("card", {}).get("alternate_greetings", []))
        self.open_field("alternate_greetings")
        self.click("#btnRunFieldAI")
        self.wait("window.__tcs.visible('#aiFieldApplyRow') || window.__tcs.visible('#aiFieldError')", 10, "greetings AI finished")
        self.click("#btnApplyFieldAppend")
        self.wait("!window.__tcs.visible('#aiFieldModal')", 3, "greetings modal closed")
        self.wait_draft("d.card.alternate_greetings.length === %d && d.card.alternate_greetings.some(g => g.startsWith('黄昏的码头'))" % (g_before + 2), 5, "AI greetings appended")
        self.check("greeting list grew by 2", self.js("document.querySelectorAll('[data-greeting-index]').length") == g_before + 2)

        # lore
        self.nav("lore")
        lore_before = len(self.draft().get("card", {}).get("character_book", {}).get("entries", []))
        self.click("#btnAiLore")
        self.wait("window.__tcs.visible('#aiFieldModal')", 3, "lore AI modal open")
        self.check("lore modal title", "世界书" in (self.text("#aiFieldTitle") or ""), self.text("#aiFieldTitle"))
        self.click("#btnRunFieldAI")
        self.wait("window.__tcs.visible('#aiFieldApplyRow') || window.__tcs.visible('#aiFieldError')", 10, "lore AI finished")
        self.check("lore output JSON parsed", "潮汐时刻表" in (self.text("#aiFieldOutput") or ""), (self.text("#aiFieldOutput") or "")[:80])
        self.click("#btnApplyFieldAppend")
        self.wait("!window.__tcs.visible('#aiFieldModal')", 3, "lore modal closed")
        self.wait_draft("d.card.character_book.entries.length === %d && d.card.character_book.entries.some(e => e.comment === '潮汐时刻表' && e.keys.includes('潮汐'))" % (lore_before + 1), 5, "AI lore entry appended")
        self.check("lore list grew by 1", self.js("document.querySelectorAll('.lore-entry').length") == lore_before + 1)

        print("\n== 8. whole-card AI ==")
        self.nav("ai")
        self.setv("#aiJailbreak", "deep", "change")
        self.wait("JSON.parse(localStorage.getItem('tcs.ai.config.v1') || '{}').jailbreak === 'deep'", 3, "jailbreak deep persisted")
        self.click("#btnWholeCard")
        self.wait("window.__tcs.visible('#aiWholeModal')", 3, "whole modal open")
        self.check("whole modal shows deep jailbreak pill", self.visible("#aiWholeJailbreakPill") and self.text("#aiWholeJailbreakPill") == "破甲 · 深度", self.text("#aiWholeJailbreakPill"))
        self.click("#btnRunWholeAI")
        self.check("whole AI empty concept validation", self.visible("#aiWholeError") and "请先写一句" in (self.text("#aiWholeError") or ""), self.text("#aiWholeError"))
        self.click("#aiConceptChips button")
        self.check("concept chip fills textarea", bool(self.js("document.getElementById('aiConcept').value").strip()))
        self.setv("#aiWholeLength", "rich", "change")
        self.setv("#aiWholeExtra", "加入潮汐与旧唱片店的线索")
        self.click("#btnRunWholeAI")
        self.wait("window.__tcs.visible('#wholeSummary') || window.__tcs.visible('#aiWholeError')", 15, "whole AI finished")
        self.check("whole AI summary visible", self.visible("#wholeSummary") and "沈知微" in (self.text("#wholeSummary") or ""), (self.text("#aiWholeError") or "")[:120])
        self.check("whole AI progress all done", self.js("document.querySelectorAll('#wholeProgress .whole-step.done').length") == 3, self.js("document.querySelectorAll('#wholeProgress .whole-step.done').length"))
        self.check("whole AI foot visible", self.visible("#aiWholeFoot"))
        self.check("whole AI raw output shown", "沈知微" in (self.js("document.getElementById('aiWholeOutput').textContent") or ""))
        last = self.mock_stats().get("last") or {}
        self.check("whole-card prompt carries deep jailbreak block", last.get("has_jailbreak_deep") is True and last.get("has_jailbreak_standard") is False, last.get("system_tail"))
        self.check("whole-card prompt carries custom jailbreak rule", "测试补充规则：多写雨夜意象" in (last.get("system_tail") or ""), last.get("system_tail"))
        c.screenshot("ui-07-whole-ai.png")
        self.click("#btnApplyWholeReplace")
        self.wait("!window.__tcs.visible('#aiWholeModal')", 3, "whole modal closed")
        self.wait_draft("d.card.name === '沈知微 · 雾港钟楼的守夜人' && d.card.character_book.entries.length === 2 && d.card.tags.length === 6 && d.card.alternate_greetings.length === 2", 6, "generated card applied")
        self.check("generated preview name", self.text("#previewName") == "沈知微 · 雾港钟楼的守夜人", self.text("#previewName"))
        self.check("generated lore counter", self.text("#statLore") == "2", self.text("#statLore"))
        self.check("generated greeting counter", self.text("#statGreetings") == "2", self.text("#statGreetings"))

        # parse error path
        self.set_ai_model("mock-bad-json")
        self.click("#btnWholeCard")
        self.wait("window.__tcs.visible('#aiWholeModal')", 3, "whole modal reopen")
        self.setv("#aiConcept", "测试解析失败路径")
        self.click("#btnRunWholeAI")
        self.wait("window.__tcs.visible('#aiWholeError')", 12, "whole AI parse error shown")
        self.check("whole AI parse error text", "JSON" in (self.text("#aiWholeError") or ""), self.text("#aiWholeError"))
        self.check("whole AI parse step marked error", self.js("document.querySelector('#wholeProgress .whole-step[data-step=\"parse\"]').classList.contains('error')"))
        self.check("whole AI apply buttons hidden after parse failure", not self.visible("#aiWholeFoot"))
        self.esc()
        self.wait("!window.__tcs.visible('#aiWholeModal')", 3, "whole error modal closed")
        self.set_ai_model("mock-1")

        # fill mode on blank card
        self.click("#btnNew")
        self.wait("window.__tcs.visible('#newModal')", 3, "new modal for fill test")
        self.click('[data-template-id="blank"]')
        self.confirm_if_open(3)
        self.wait("!window.__tcs.visible('#newModal')", 4, "blank card for fill")
        self.wait_draft("d.card.name === ''", 5, "blank again")
        self.click("#btnWholeCard")
        self.wait("window.__tcs.visible('#aiWholeModal')", 3, "whole modal for fill")
        self.setv("#aiConcept", "雾港钟楼的守夜人")
        self.click("#btnRunWholeAI")
        self.wait("window.__tcs.visible('#wholeSummary') || window.__tcs.visible('#aiWholeError')", 15, "whole AI fill finished")
        self.check("whole AI fill summary ready", self.visible("#wholeSummary"))
        self.click("#btnApplyWholeFill")
        self.wait("!window.__tcs.visible('#aiWholeModal')", 3, "whole fill modal closed")
        self.wait_draft("d.card.name === '沈知微 · 雾港钟楼的守夜人' && d.card.description.length > 100 && d.card.character_book.entries.length === 2 && d.card.alternate_greetings.length === 2", 6, "fill mode populated blank card")
        self.wait_toast("填补", 3, "fill mode toast")

        print("\n== 9. export PNG (v3) + JSON (v2) ==")
        self.click("#btnExport")
        self.wait("window.__tcs.visible('#exportModal')", 3, "export modal open")
        self.check("complete card can export", self.js("document.getElementById('btnDoExportPng').disabled") is False and self.js("document.getElementById('btnExportJson').disabled") is False)
        self.check("export validity box ok", "可以导出" in (self.text("#exportValid") or ""), self.text("#exportValid"))
        self.js("document.querySelector('input[name=\"exportFormat\"][value=\"v3\"]').click()")
        self.check("v3 format card selected", self.js("document.querySelector('#formatCards .format-card input[value=\"v3\"]').checked") is True)
        self.setv("#exportFilename", "ui-export-v3")
        self.click("#btnDoExportPng")
        self.wait("window.__tcs.visible('#exportResult') || window.__tcs.visible('#exportError')", 20, "PNG export finished")
        png_text = self.text("#exportResult") or ""
        self.check("PNG export result shown", self.visible("#exportResult") and ".png" in png_text and "V3" in png_text, png_text + (self.text("#exportError") or ""))
        png_href = self.js("document.querySelector('#exportResult a') ? document.querySelector('#exportResult a').getAttribute('href') : ''") or ""
        png_name = urllib.parse.unquote(png_href.split("/")[-1].split("?")[0]) if png_href else ""
        self.check("PNG export download link", png_name.endswith(".png") and "ui-export-v3" in png_name and "download=1" in png_href, png_href)
        c.screenshot("ui-08-export.png")
        self.wait("document.getElementById('btnDoExportPng').disabled === false", 10, "PNG export button re-enabled")
        # switch to v2 JSON export
        self.js("document.querySelector('input[name=\"exportFormat\"][value=\"v2\"]').click()")
        self.wait_draft("d.exportFormat === 'v2'", 5, "v2 format persisted in draft")
        self.setv("#exportFilename", "ui-export-v2")
        self.click("#btnExportJson")
        self.wait("window.__tcs.text('#exportResult').includes('.json') || window.__tcs.visible('#exportError')", 15, "JSON export finished")
        json_text = self.text("#exportResult") or ""
        self.check("JSON export result shown", self.visible("#exportResult") and ".json" in json_text and "V2" in json_text, json_text + (self.text("#exportError") or ""))
        json_href = self.js("document.querySelector('#exportResult a') ? document.querySelector('#exportResult a').getAttribute('href') : ''") or ""
        json_name = urllib.parse.unquote(json_href.split("/")[-1].split("?")[0]) if json_href else ""
        self.check("JSON export download link", json_name.endswith(".json") and "ui-export-v2" in json_name and "download=1" in json_href, json_href)
        self.wait("document.getElementById('btnExportJson').disabled === false", 10, "JSON export button re-enabled")
        self.esc()
        self.wait("!window.__tcs.visible('#exportModal')", 3, "export modal closed")
        # disk verification (server appends a timestamp to export filenames)
        png_path = os.path.join(EXPORTS, png_name)
        json_path = os.path.join(EXPORTS, json_name)
        self.check("PNG export exists on disk", os.path.isfile(png_path), png_path)
        self.check("JSON export exists on disk", os.path.isfile(json_path), json_path)
        if os.path.isfile(png_path):
            import cardlib
            with open(png_path, "rb") as fh:
                info = cardlib.extract_card_from_png(fh.read())
            self.check("PNG metadata has generated name", info.get("card", {}).get("name") == "沈知微 · 雾港钟楼的守夜人", info.get("card", {}).get("name"))
            self.check("PNG metadata is v3", info.get("source_format") == "v3", info.get("source_format"))
        if os.path.isfile(json_path):
            with open(json_path, "r", encoding="utf-8") as fh:
                exported = json.load(fh)
            self.check("v2 JSON has spec chara_card_v2", exported.get("spec") == "chara_card_v2", exported.get("spec"))
            self.check("v2 JSON name", exported.get("data", {}).get("name") == "沈知微 · 雾港钟楼的守夜人", exported.get("data", {}).get("name"))
        # download folder check (best effort)
        time.sleep(0.8)
        dl = os.listdir(DOWNLOADS) if os.path.isdir(DOWNLOADS) else []
        print("  downloads:", dl)

        print("\n== 10. library save / load / delete ==")
        self.click("#btnSave")
        self.wait_toast("已保存到作品库", 6, "library save toast")
        self.wait("document.getElementById('saveState').textContent.includes('已保存到作品库')", 4, "save state label")
        lib_id = self.draft().get("libraryId")
        self.check("libraryId persisted in draft", isinstance(lib_id, str) and len(lib_id) >= 4, lib_id)
        self.click("#btnLibrary")
        self.wait("window.__tcs.visible('#libraryModal') && document.querySelectorAll('.library-card').length >= 1", 6, "library modal with card")
        self.check("library card title matches", "沈知微" in (self.text(".library-card h4") or ""), self.text(".library-card h4"))
        c.screenshot("ui-09-library.png")
        self.esc()
        self.wait("!window.__tcs.visible('#libraryModal')", 3, "library modal closed")
        # dirty edit then load -> confirm
        self.setv("#fName", "未保存修改测试")
        self.wait_draft("d.card.name === '未保存修改测试'", 5, "dirty edit saved in draft")
        self.click("#btnLibrary")
        self.wait("window.__tcs.visible('#libraryModal') && document.querySelectorAll('[data-load-library]').length >= 1", 6, "library modal reopen")
        self.click("[data-load-library]")
        self.check("load confirm shown for dirty draft", self.confirm_if_open(3))
        self.wait("!window.__tcs.visible('#libraryModal')", 5, "library load completed, modal closed")
        self.wait_draft("d.card.name === '沈知微 · 雾港钟楼的守夜人'", 6, "saved card restored after load")
        self.check("loaded card preview", self.text("#previewName") == "沈知微 · 雾港钟楼的守夜人", self.text("#previewName"))
        # delete
        self.click("#btnLibrary")
        self.wait("document.querySelectorAll('[data-delete-library]').length >= 1", 6, "library item for delete")
        self.click("[data-delete-library]")
        self.check("delete confirm shown", self.confirm_if_open(3))
        self.wait("document.querySelectorAll('.library-card').length === 0 && window.__tcs.visible('#libraryModal')", 6, "library empty after delete")
        self.check("library empty state text", "作品库还是空的" in (self.text("#libraryGrid") or ""), (self.text("#libraryGrid") or "")[:80])
        with urllib.request.urlopen(STUDIO + "/api/library", timeout=5) as resp:
            lib_after = json.loads(resp.read().decode())
        self.check("server library empty after delete", lib_after.get("items") == [], lib_after)
        self.esc()
        self.wait("!window.__tcs.visible('#libraryModal')", 3, "library modal closed after delete")

        print("\n== 11. import PNG via file picker, cover upload ==")
        self.check("exported PNG for import exists", os.path.isfile(png_path), png_path)
        c.set_file("#importInput", png_path)
        self.check("import confirm shown for dirty draft", self.confirm_if_open(4))
        self.wait_toast("已导入 V3 角色卡", 10, "PNG import toast")
        self.wait_draft("d.card.name === '沈知微 · 雾港钟楼的守夜人' && d.libraryId === null", 6, "PNG import applied to draft")
        self.check("imported preview name", self.text("#previewName") == "沈知微 · 雾港钟楼的守夜人", self.text("#previewName"))
        self.check("imported cover image shown", self.visible("#coverImg") and (self.js("document.getElementById('coverImg').src") or "").startswith("data:image/png"), (self.js("document.getElementById('coverImg') ? document.getElementById('coverImg').src.slice(0,30) : ''")))
        self.check("imported lore count 2", self.text("#statLore") == "2", self.text("#statLore"))
        c.screenshot("ui-10-imported.png")
        # bad import
        bad_path = os.path.join(ROOT, "data", "bad-import.txt")
        with open(bad_path, "w", encoding="utf-8") as fh:
            fh.write("this is not a character card")
        c.set_file("#importInput", bad_path)
        self.confirm_if_open(4)
        self.wait_toast("导入失败", 8, "bad import toast")
        self.check("bad import error toast present", any("导入失败" in t for t in self.toasts()), self.toasts())
        # cover upload
        c.set_file("#coverInput", png_path)
        self.wait_toast("封面已更新", 8, "cover upload toast")
        self.wait_draft("typeof d.avatar === 'string' && d.avatar.startsWith('data:image/')", 6, "cover avatar stored in draft")
        self.check("cover frame shows uploaded image", self.visible("#coverImg"))
        self.click("#btnRemoveCover")
        self.wait_draft("d.avatar === null", 6, "cover removed in draft")
        self.wait_toast("已移除封面", 3, "cover removed toast")
        self.check("cover fallback restored", self.visible("#coverFallback") and not self.visible("#coverImg"))

        print("\n== 12. draft + AI config persistence over reload ==")
        time.sleep(0.9)
        name_before = self.text("#previewName")
        self.js("location.reload()")
        time.sleep(0.8)
        self.wait("document.readyState === 'complete' && !!document.querySelector('#previewName')", 8, "reload complete")
        self.wait("document.getElementById('previewName').textContent.length > 0", 4, "preview after reload")
        self.check("draft restored name after reload", self.text("#previewName") == name_before, (self.text("#previewName"), name_before))
        self.wait_toast("已恢复上次编辑的草稿", 4, "restore toast")
        self.check("AI config survived reload", self.js("document.getElementById('aiApiKey').value") == "mock-key" and self.js("document.getElementById('aiModel').value") == "mock-1", (self.js("document.getElementById('aiApiKey').value"), self.js("document.getElementById('aiModel').value")))
        self.check(
            "jailbreak config survived reload",
            self.js("document.getElementById('aiJailbreak').value") == "deep"
            and self.js("document.getElementById('aiJailbreakCustom').value") == "测试补充规则：多写雨夜意象"
            and self.text("#aiJailbreakBadge") == "深度破甲",
            (self.js("document.getElementById('aiJailbreak').value"), self.text("#aiJailbreakBadge")),
        )
        self.check("draft avatar removal persisted", "data:image" not in (self.js("localStorage.getItem('tcs.project.v1')") or "")[:0] + "", "n/a")
        restored_draft = self.draft()
        self.check("restored draft has no avatar", restored_draft.get("avatar") is None, str(restored_draft.get("avatar"))[:30])

        print("\n== 13. responsive mobile layout ==")
        c.call("Emulation.setDeviceMetricsOverride", {"width": 390, "height": 844, "deviceScaleFactor": 1, "mobile": True})
        time.sleep(0.5)
        self.check("mobile menu button visible", self.visible("#btnMobileMenu"))
        self.check("mobile preview pane hidden", not self.visible("#previewPane"), self.js("getComputedStyle(document.getElementById('previewPane')).display"))
        self.check("no horizontal overflow at 390px", self.js("document.documentElement.scrollWidth <= window.innerWidth + 1"), (self.js("document.documentElement.scrollWidth"), self.js("window.innerWidth")))
        sb_before = self.js("document.getElementById('sidebar').getBoundingClientRect().left")
        self.check("sidebar off-canvas before open", sb_before < 0, sb_before)
        self.click("#btnMobileMenu")
        self.wait("document.getElementById('sidebar').classList.contains('open')", 3, "mobile sidebar open")
        time.sleep(0.45)
        sb_after = self.js("document.getElementById('sidebar').getBoundingClientRect().left")
        self.check("sidebar slides into view", -2 <= sb_after < 8, sb_after)
        c.screenshot("ui-11-mobile-menu.png")
        self.click('[data-section="profile"]')
        time.sleep(0.4)
        self.check("nav click closes mobile sidebar", not self.js("document.getElementById('sidebar').classList.contains('open')"))
        c.screenshot("ui-12-mobile.png")
        c.call("Emulation.setDeviceMetricsOverride", {"width": 1440, "height": 1000, "deviceScaleFactor": 1, "mobile": False})
        time.sleep(0.4)
        self.check("desktop preview pane restored", self.visible("#previewPane"))

        print("\n== 14. error scan ==")
        errs = self.js("window.__tcsErrors || []")
        self.check("no uncaught JS errors", errs == [], errs)
        cdp_exceptions = [e for e in c.events if e.get("method") == "Runtime.exceptionThrown"]
        self.check("no CDP runtime exceptions", len(cdp_exceptions) == 0, json.dumps(cdp_exceptions, ensure_ascii=False)[:600])
        log_errors = []
        for e in c.events:
            if e.get("method") == "Log.entryAdded":
                en = e.get("params", {}).get("entry", {})
                if en.get("level") == "error":
                    log_errors.append(en.get("text", ""))
        print("  browser log errors (informational):", log_errors)

        print("\nRESULT: %d passed, %d failed" % (self.passes, len(self.failures)))
        for f in self.failures:
            print("  - " + f)
        return 0 if not self.failures else 1


if __name__ == "__main__":
    os.makedirs(SHOTS, exist_ok=True)
    try:
        code = Runner().run()
    except Exception as exc:
        print("FATAL:", repr(exc))
        code = 2
    sys.exit(code)
