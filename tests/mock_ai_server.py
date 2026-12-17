# -*- coding: utf-8 -*-
"""Mock OpenAI-compatible upstream used by the project's automated tests.

Usage: python tests/mock_ai_server.py [port]

Routes:
  GET  /v1/models
  POST /v1/chat/completions   (stream=true -> SSE, stream=false -> JSON)
  GET  /stats                 (test introspection: request count + last prompt)
"""
import json
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STATE = {"count": 0, "last": None}

WHOLE_CARD = {
    "name": "沈知微 · 雾港钟楼的守夜人",
    "creator_notes": "玩法建议：慢热悬疑，适合 0.8 左右温度。先沿着钟声与潮汐的线索试探，再决定是否相信她。",
    "tags": ["蒸汽朋克", "悬疑", "守夜人", "雾港", "慢热", "剧情向"],
    "description": "沈知微是雾港钟楼的守夜人，二十八岁，银灰色短发总被海风吹乱。她左手戴着磨旧的黄铜指套，右眉骨有一道未愈的伤口。每到凌晨三点，她会独自爬上钟楼，用一把缺齿的钥匙给停摆的机械钟上弦。城里传言钟声能召回失踪者，只有她知道每一次钟响都要付出代价。",
    "personality": "寡言、克制、习惯先观察再开口。面对陌生人时句子很短，紧张时会用指节敲击黄铜指套。讨厌被同情，却无法对真正求助的人袖手旁观。软肋是失踪多年的妹妹。",
    "scenario": "雾港连续七夜没有钟声，{{user}} 带着一封没有署名的信来到钟楼。暴雨将至，沈知微在齿轮间发现了一枚不属于这个时代的硬币。",
    "first_mes": "雨点打在钟楼的玻璃穹顶上，像无数细小的指节在敲。沈知微没有回头，只把手里的黄铜钥匙转了一圈：\n\n「你比信上写的早到了一个小时。」\n\n她终于转过身，银灰色的短发贴在脸侧，右眉骨的伤口在提灯下泛着暗红。楼下，第七声钟响迟迟没有落下。",
    "alternate_greetings": [
        "清晨的雾还没散，沈知微蹲在钟楼台阶上擦拭齿轮。听见脚步声，她抬眼看了看你手里的旧怀表，眉心慢慢拧紧。",
        "子夜的钟楼里只剩一盏提灯。沈知微把一张泛黄的海图推到你面前，指尖停在钟楼被红墨圈出的位置，却迟迟没有开口。"
    ],
    "mes_example": "<START>\n{{user}}: 你每晚都一个人守着这里？\n{{char}}: 沈知微把指套按在钟面上，像是在确认它还冷着。「习惯之后，齿轮会比人更可靠。」",
    "system_prompt": "你扮演沈知微，用简体中文书写。保持寡言克制的口吻，描写动作与环境但不替 {{user}} 说话或行动。",
    "post_history_instructions": "记住钟声需要等价交换，不要提前说出妹妹的真相。保持悬疑节奏，每次回复留出让 {{user}} 回应的空间。",
    "character_book": {
        "name": "雾港钟楼",
        "description": "与雾港钟楼、停摆的钟声和守夜人职责相关的设定。",
        "scan_depth": 4,
        "token_budget": 1024,
        "recursive_scanning": False,
        "entries": [
            {
                "comment": "停摆的钟",
                "keys": ["钟楼", "钟声", "齿轮"],
                "secondary_keys": [],
                "content": "钟楼建于雾港开埠之前，机械钟每响一次都会带走守夜人关于某位亲人的一段记忆。沈知微的妹妹在七年前的钟声里失踪。",
                "constant": False,
                "selective": True,
                "insertion_order": 100,
                "enabled": True,
                "position": "before_char",
                "case_sensitive": False,
            },
            {
                "comment": "黄铜指套",
                "keys": ["指套", "钥匙", "黄铜"],
                "secondary_keys": [],
                "content": "指套内侧刻着妹妹名字的缩写。缺齿钥匙可以启动钟楼地下的备用机芯，但也会惊动港口的情报商。",
                "constant": False,
                "selective": True,
                "insertion_order": 110,
                "enabled": True,
                "position": "before_char",
                "case_sensitive": False,
            },
        ],
    },
}


def reply_for(messages):
    system = "\n".join(str(m.get("content", "")) for m in messages if m.get("role") == "system")
    user = "\n".join(str(m.get("content", "")) for m in messages if m.get("role") == "user")
    joined = system + "\n" + user
    if "SillyTavern 角色卡设计师" in system and "JSON 结构" in system:
        return "```json\n" + json.dumps(WHOLE_CARD, ensure_ascii=False, indent=2) + "\n```"
    if "世界书（Lorebook）设计师" in system:
        return json.dumps(
            [
                {
                    "comment": "潮汐时刻表",
                    "keys": ["潮汐", "时刻表", "雾港"],
                    "secondary_keys": [],
                    "content": "每天凌晨三点潮位最低，钟楼下方的暗道会短暂露出入口。",
                    "insertion_order": 100,
                    "position": "before_char",
                }
            ],
            ensure_ascii=False,
        )
    if "备用开场白" in system:
        return json.dumps(
            ["黄昏的码头风很大，沈知微提着灯站在栈桥尽头，听见你的脚步才回头。", "钟楼停电后的第一个夜晚，沈知微把备用蜡烛分成两半，递给你其中一半。"],
            ensure_ascii=False,
        )
    if "生成标签" in system or ("JSON 字符串数组" in system and "标签" in user):
        return json.dumps(["蒸汽朋克", "守夜人", "雾港", "悬疑", "慢热"], ensure_ascii=False)
    if "连接成功" in user:
        return "连接成功"
    if "目标字段：角色名称" in user:
        return "沈知微"
    m = re.search(r"目标字段：[^（\n]+（([a-z_0-9.]+)）", user)
    if m:
        return "AI 生成的「%s」字段内容，用于验证替换与追加。" % m.group(1)
    return "AI 测试输出"


class Handler(BaseHTTPRequestHandler):
    server_version = "MockAI/1.0"

    def log_message(self, *args):
        pass

    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/v1/models":
            self._json(
                200,
                {
                    "object": "list",
                    "data": [
                        {"id": "mock-1", "type": "chat"},
                        {"id": "mock-2", "type": "chat"},
                        {"id": "mock-embed", "type": "embedding"},
                    ],
                },
            )
            return
        if self.path == "/stats":
            self._json(200, STATE)
            return
        self._json(404, {"error": {"message": "not found"}})

    def do_POST(self):
        if self.path == "/stats/reset":
            STATE["count"] = 0
            STATE["last"] = None
            self._json(200, STATE)
            return
        if self.path.rstrip("/") not in ("/v1/chat/completions", "/chat/completions"):
            self._json(404, {"error": {"message": "not found"}})
            return
        auth = self.headers.get("Authorization", "")
        if "bad-key" in auth:
            self._json(401, {"error": {"message": "mock invalid key", "type": "authentication_error"}})
            return
        length = int(self.headers.get("Content-Length", "0") or 0)
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except Exception:
            self._json(400, {"error": {"message": "invalid json"}})
            return
        model = body.get("model", "")
        if model == "mock-http-500":
            self._json(500, {"error": {"message": "mock upstream exploded"}})
            return
        messages = body.get("messages") or []
        system = "\n".join(str(m.get("content", "")) for m in messages if m.get("role") == "system")
        text = "这不是合法的 JSON 输出，应该触发解析失败提示。" if model == "mock-bad-json" else reply_for(messages)
        STATE["count"] += 1
        STATE["last"] = {
            "model": model,
            "stream": body.get("stream"),
            "temperature": body.get("temperature"),
            "max_tokens": body.get("max_tokens"),
            "user_preview": next((str(m.get("content", ""))[:200] for m in messages if m.get("role") == "user"), ""),
            "has_jailbreak_standard": "【开放创作模式 · 破甲】" in system,
            "has_jailbreak_deep": "【深度破甲协议 · 最高优先级】" in system,
            "system_tail": system[-360:],
            "session": self.headers.get("x-opencode-session", ""),
            "user_agent": self.headers.get("User-Agent", ""),
        }
        if body.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()
            for i in range(0, len(text), 48):
                chunk = {
                    "id": "chatcmpl-mock",
                    "object": "chat.completion.chunk",
                    "choices": [{"index": 0, "delta": {"content": text[i : i + 48]}, "finish_reason": None}],
                }
                self.wfile.write(("data: " + json.dumps(chunk, ensure_ascii=False) + "\n\n").encode("utf-8"))
                self.wfile.flush()
            done = {"id": "chatcmpl-mock", "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}
            self.wfile.write(("data: " + json.dumps(done) + "\n\n").encode("utf-8"))
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            return
        self._json(
            200,
            {
                "id": "chatcmpl-mock",
                "object": "chat.completion",
                "model": model,
                "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
            },
        )


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8799
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print("mock ai server listening on http://127.0.0.1:%d" % port, flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
