# -*- coding: utf-8 -*-
"""Local web server and API for Tavern Card Studio."""
from __future__ import annotations

import argparse
import base64
import binascii
import json
import mimetypes
import os
import re
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from PIL import __version__ as PILLOW_VERSION
except Exception:  # pragma: no cover
    PILLOW_VERSION = "missing"

import cardlib

APP_NAME = "Tavern Card Studio"
APP_VERSION = "1.1.3"

IS_FROZEN = bool(getattr(sys, "frozen", False))
if IS_FROZEN:
    # One-file builds unpack bundled static assets into _MEIPASS; user data stays beside the exe.
    RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    BASE_DIR = Path(sys.executable).resolve().parent
else:
    RESOURCE_DIR = Path(__file__).resolve().parent
    BASE_DIR = RESOURCE_DIR

STATIC_DIR = RESOURCE_DIR / "static"
DATA_DIR = BASE_DIR / "data"
LIBRARY_DIR = DATA_DIR / "library"
EXPORT_DIR = DATA_DIR / "exports"

MAX_BODY_BYTES = 32 * 1024 * 1024
ID_RE = re.compile(r"^[a-zA-Z0-9_-]{4,64}$")

MIME_OVERRIDES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
}


def ensure_dirs() -> None:
    for directory in (DATA_DIR, LIBRARY_DIR, EXPORT_DIR):
        directory.mkdir(parents=True, exist_ok=True)


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def json_bytes(obj: Any) -> bytes:
    return json.dumps(obj, ensure_ascii=False).encode("utf-8")


def find_free_port(host: str, preferred: int) -> int:
    for port in range(preferred, preferred + 25):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind((host, port))
                return port
            except OSError:
                continue
    raise RuntimeError(f"端口 {preferred}-{preferred + 24} 都被占用")


# --------------------------------------------------------------------------- #
# AI proxy helpers
# --------------------------------------------------------------------------- #


def _normalize_ai_base(base_url: Any) -> str:
    if not isinstance(base_url, str) or not base_url.strip():
        raise ValueError("请先填写 API Base URL")
    base = base_url.strip().rstrip("/")
    parsed = urllib.parse.urlsplit(base)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("API Base URL 必须是 http:// 或 https:// 开头的完整地址")
    if parsed.query:
        raise ValueError("API Base URL 不应包含查询参数")
    marker = "/chat/completions"
    if base.endswith(marker):
        base = base[: -len(marker)]
    parsed = urllib.parse.urlsplit(base)
    if parsed.path in ("", "/"):
        base = base.rstrip("/") + "/v1"
    return base.rstrip("/")


def _ai_headers(api_key: str, stream: bool = False, session_id: str = "") -> Dict[str, str]:
    headers = {
        "Content-Type": "application/json",
        "Accept": "text/event-stream" if stream else "application/json",
        "User-Agent": f"TavernCardStudio/{APP_VERSION}",
    }
    if api_key:
        headers["Authorization"] = f"Bearer {api_key.strip()}"
    if session_id and re.match(r"^[A-Za-z0-9._:-]{8,128}$", session_id):
        headers["x-opencode-session"] = session_id
    return headers


def _extract_error_message(exc: Exception) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        try:
            raw = exc.read().decode("utf-8", errors="replace")
        except Exception:
            raw = ""
        message = raw[:600] if raw else str(exc.reason)
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict):
                err = obj.get("error")
                if isinstance(err, dict) and err.get("message"):
                    message = str(err["message"])
                elif isinstance(err, str):
                    message = err
                elif obj.get("message"):
                    message = str(obj["message"])
                elif obj.get("detail"):
                    message = str(obj["detail"])
        except Exception:
            pass
        return f"上游接口返回 {exc.code}：{message}"
    if isinstance(exc, urllib.error.URLError):
        return f"连接上游接口失败：{exc.reason}"
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return "连接上游接口超时，请检查网络、Base URL 或稍后重试"
    return f"调用上游接口失败：{exc}"


def _build_chat_payload(config: Dict[str, Any], messages: List[Dict[str, str]], stream: bool) -> Dict[str, Any]:
    model = str(config.get("model") or "").strip()
    if not model:
        raise ValueError("请先选择或填写模型名称")
    if not isinstance(messages, list) or not messages:
        raise ValueError("缺少对话消息")
    clean_messages: List[Dict[str, str]] = []
    for msg in messages:
        if not isinstance(msg, dict):
            continue
        role = str(msg.get("role") or "user")
        content = msg.get("content")
        if role not in ("system", "user", "assistant"):
            role = "user"
        if not isinstance(content, str):
            content = "" if content is None else str(content)
        clean_messages.append({"role": role, "content": content})
    if not clean_messages:
        raise ValueError("缺少对话消息")

    payload: Dict[str, Any] = {
        "model": model,
        "messages": clean_messages,
        "stream": stream,
    }
    if not config.get("omitTemperature"):
        try:
            temperature = float(config.get("temperature", 0.85))
        except (TypeError, ValueError):
            temperature = 0.85
        payload["temperature"] = max(0.0, min(2.0, temperature))
    try:
        max_tokens = int(config.get("maxTokens", 2048))
    except (TypeError, ValueError):
        max_tokens = 2048
    if max_tokens > 0:
        payload["max_tokens"] = max(64, min(32768, max_tokens))
    if config.get("topP") not in (None, ""):
        try:
            top_p = float(config["topP"])
            if 0 < top_p <= 1:
                payload["top_p"] = top_p
        except (TypeError, ValueError):
            pass
    return payload


def _write_sse(obj: Any) -> bytes:
    return b"data: " + json.dumps(obj, ensure_ascii=False).encode("utf-8") + b"\n\n"


# --------------------------------------------------------------------------- #
# Library storage
# --------------------------------------------------------------------------- #


def _library_paths(card_id: str) -> Tuple[Path, Path]:
    if not ID_RE.match(card_id or ""):
        raise ValueError("无效的作品 ID")
    return LIBRARY_DIR / f"{card_id}.json", LIBRARY_DIR / f"{card_id}.png"


def _library_summary(record: Dict[str, Any]) -> Dict[str, Any]:
    card = record.get("card") or {}
    updated = float(record.get("updated_ts") or 0)
    has_avatar = bool(record.get("has_avatar"))
    return {
        "id": record.get("id"),
        "title": record.get("title") or card.get("name") or "未命名角色",
        "role_name": card.get("name") or "",
        "creator": card.get("creator") or "",
        "tags": list(card.get("tags") or [])[:6],
        "updated_at": record.get("updated_at") or "",
        "updated_ts": updated,
        "has_avatar": has_avatar,
        "avatar_url": f"/api/library/{record.get('id')}/avatar?v={int(updated)}" if has_avatar else None,
        "export_format": record.get("export_format") or "v2",
    }


def list_library() -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for path in LIBRARY_DIR.glob("*.json"):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(record, dict) and isinstance(record.get("card"), dict):
                record["has_avatar"] = (LIBRARY_DIR / f"{path.stem}.png").exists()
                items.append(_library_summary(record))
        except Exception:
            continue
    items.sort(key=lambda x: x.get("updated_ts") or 0, reverse=True)
    return items


def load_library_record(card_id: str) -> Dict[str, Any]:
    json_path, png_path = _library_paths(card_id)
    if not json_path.exists():
        raise FileNotFoundError("作品不存在或已被删除")
    record = json.loads(json_path.read_text(encoding="utf-8"))
    card = cardlib.normalize_card(record.get("card") or {})
    avatar = None
    if png_path.exists():
        avatar = "data:image/png;base64," + base64.b64encode(png_path.read_bytes()).decode("ascii")
    return {
        "id": card_id,
        "card": card,
        "avatar": avatar,
        "updated_at": record.get("updated_at") or "",
        "export_format": record.get("export_format") or "v2",
    }


def save_library_record(payload: Dict[str, Any]) -> Dict[str, Any]:
    raw_card = payload.get("card")
    if not isinstance(raw_card, dict):
        raise ValueError("缺少有效的角色卡数据")
    card = cardlib.normalize_card(raw_card)
    card_id = str(payload.get("id") or "").strip()
    if card_id and not ID_RE.match(card_id):
        raise ValueError("无效的作品 ID")
    if not card_id:
        card_id = uuid.uuid4().hex[:12]
    json_path, png_path = _library_paths(card_id)

    avatar_value = payload.get("avatar")
    has_avatar = False
    if avatar_value:
        raw_avatar = cardlib.parse_data_url(avatar_value)
        image = cardlib.open_avatar_image(raw_avatar or b"")
        # Store avatars as PNG; this also downscales oversized uploads once.
        if image.mode not in ("RGB", "RGBA"):
            image = image.convert("RGBA")
        image.save(png_path, format="PNG", optimize=True)
        has_avatar = True

    if has_avatar and png_path.exists():
        pass
    elif png_path.exists() and payload.get("keep_avatar") is not True:
        # The editor state has no avatar, so the library copy should mirror it.
        try:
            png_path.unlink()
        except OSError:
            pass

    ts = time.time()
    record = {
        "id": card_id,
        "title": card.get("name") or "未命名角色",
        "updated_at": now_iso(),
        "updated_ts": ts,
        "card": card,
        "export_format": payload.get("export_format") if payload.get("export_format") in ("v2", "v3") else "v2",
    }
    json_path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    record["has_avatar"] = png_path.exists()
    return _library_summary(record)


def delete_library_record(card_id: str) -> None:
    json_path, png_path = _library_paths(card_id)
    if not json_path.exists():
        raise FileNotFoundError("作品不存在或已被删除")
    for path in (json_path, png_path):
        try:
            if path.exists():
                path.unlink()
        except OSError:
            pass


# --------------------------------------------------------------------------- #
# Export helpers
# --------------------------------------------------------------------------- #


def export_card_png(payload: Dict[str, Any]) -> Dict[str, Any]:
    card = payload.get("card")
    if not isinstance(card, dict):
        raise ValueError("缺少有效的角色卡数据")
    fmt = str(payload.get("format") or "v2").lower()
    if fmt not in ("v2", "v3"):
        raise ValueError("导出格式仅支持 v2 或 v3")
    normalized = cardlib.normalize_card(card)
    analysis = cardlib.analyze_card(normalized)
    if not analysis["ok"]:
        raise ValueError("；".join(analysis["errors"]))
    png_bytes, _export_obj = cardlib.render_card_png(normalized, fmt, payload.get("avatar"))
    stem = cardlib.safe_stem(str(payload.get("filename") or normalized.get("name") or "character"))
    filename = f"{stem}-{time.strftime('%Y%m%d-%H%M%S')}.png"
    suffix = 2
    target = EXPORT_DIR / filename
    while target.exists():
        filename = f"{stem}-{time.strftime('%Y%m%d-%H%M%S')}-{suffix}.png"
        target = EXPORT_DIR / filename
        suffix += 1
    target.write_bytes(png_bytes)
    return {
        "ok": True,
        "url": f"/files/exports/{urllib.parse.quote(filename)}",
        "filename": filename,
        "size": len(png_bytes),
        "format": fmt,
        "score": analysis["score"],
    }


def export_card_json(payload: Dict[str, Any]) -> Dict[str, Any]:
    card = payload.get("card")
    if not isinstance(card, dict):
        raise ValueError("缺少有效的角色卡数据")
    fmt = str(payload.get("format") or "v2").lower()
    if fmt not in ("v2", "v3"):
        raise ValueError("导出格式仅支持 v2 或 v3")
    normalized = cardlib.normalize_card(card)
    analysis = cardlib.analyze_card(normalized)
    if not analysis["ok"]:
        raise ValueError("；".join(analysis["errors"]))
    export_obj = cardlib.build_export_card(normalized, fmt)
    stem = cardlib.safe_stem(str(payload.get("filename") or normalized.get("name") or "character"))
    filename = f"{stem}-{time.strftime('%Y%m%d-%H%M%S')}.json"
    suffix = 2
    target = EXPORT_DIR / filename
    while target.exists():
        filename = f"{stem}-{time.strftime('%Y%m%d-%H%M%S')}-{suffix}.json"
        target = EXPORT_DIR / filename
        suffix += 1
    target.write_text(json.dumps(export_obj, ensure_ascii=False, indent=2), encoding="utf-8")
    raw = target.read_bytes()
    return {
        "ok": True,
        "url": f"/files/exports/{urllib.parse.quote(filename)}",
        "filename": filename,
        "size": len(raw),
        "format": fmt,
    }


# --------------------------------------------------------------------------- #
# HTTP handler
# --------------------------------------------------------------------------- #


class StudioHandler(BaseHTTPRequestHandler):
    server_version = f"TavernCardStudio/{APP_VERSION}"
    protocol_version = "HTTP/1.1"

    # ----- low-level helpers ----- #

    def log_message(self, fmt: str, *args: Any) -> None:
        stamp = time.strftime("%H:%M:%S")
        sys.stderr.write(f"[{stamp}] {self.address_string()} {fmt % args}\n")

    def _send_bytes(self, status: int, body: bytes, content_type: str, extra_headers: Optional[Dict[str, str]] = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if extra_headers:
            for key, value in extra_headers.items():
                self.send_header(key, value)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            pass

    def _send_json(self, status: int, obj: Any, extra_headers: Optional[Dict[str, str]] = None) -> None:
        headers = {"Cache-Control": "no-store"}
        if extra_headers:
            headers.update(extra_headers)
        self._send_bytes(status, json_bytes(obj), "application/json; charset=utf-8", headers)

    def _send_error_json(self, status: int, message: str, **extra: Any) -> None:
        payload = {"ok": False, "error": message}
        payload.update(extra)
        self._send_json(status, payload)

    def _read_body(self) -> bytes:
        length_header = self.headers.get("Content-Length")
        if not length_header:
            return b""
        try:
            length = int(length_header)
        except ValueError as exc:
            raise ValueError("无效的 Content-Length") from exc
        if length < 0 or length > MAX_BODY_BYTES:
            raise ValueError("请求体过大或长度非法")
        return self.rfile.read(length)

    def _read_json(self) -> Dict[str, Any]:
        raw = self._read_body()
        if not raw:
            return {}
        try:
            obj = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"请求 JSON 格式错误：{exc}") from exc
        if not isinstance(obj, dict):
            raise ValueError("请求 JSON 必须是对象")
        return obj

    def _serve_file(self, path: Path, cache: str = "no-cache") -> None:
        if not path.exists() or not path.is_file():
            self._send_error_json(HTTPStatus.NOT_FOUND, "文件不存在")
            return
        ctype = MIME_OVERRIDES.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        self._send_bytes(HTTPStatus.OK, path.read_bytes(), ctype, {"Cache-Control": cache})

    # ----- GET ----- #

    def do_GET(self) -> None:  # noqa: N802
        try:
            parsed = urllib.parse.urlsplit(self.path)
            path = urllib.parse.unquote(parsed.path)
            if path == "/api/health":
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "app": APP_NAME,
                        "version": APP_VERSION,
                        "pillow": PILLOW_VERSION,
                        "data_dir": str(DATA_DIR),
                    },
                )
                return
            if path == "/api/library":
                self._send_json(HTTPStatus.OK, {"ok": True, "items": list_library()})
                return
            if path.startswith("/api/library/"):
                rest = path[len("/api/library/") :]
                if rest.endswith("/avatar"):
                    card_id = rest[: -len("/avatar")]
                    try:
                        _json_path, png_path = _library_paths(card_id)
                    except ValueError as exc:
                        self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
                        return
                    if not png_path.exists():
                        self._send_error_json(HTTPStatus.NOT_FOUND, "封面不存在")
                        return
                    self._send_bytes(HTTPStatus.OK, png_path.read_bytes(), "image/png", {"Cache-Control": "no-cache"})
                    return
                card_id = rest.strip("/")
                try:
                    result = load_library_record(card_id)
                except ValueError as exc:
                    self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
                    return
                except FileNotFoundError as exc:
                    self._send_error_json(HTTPStatus.NOT_FOUND, str(exc))
                    return
                self._send_json(HTTPStatus.OK, {"ok": True, **result})
                return

            if path.startswith("/files/exports/"):
                name = path[len("/files/exports/") :]
                if "/" in name or "\\" in name or name in ("", ".", ".."):
                    self._send_error_json(HTTPStatus.BAD_REQUEST, "无效的文件名")
                    return
                target = (EXPORT_DIR / name).resolve()
                if target.parent != EXPORT_DIR.resolve():
                    self._send_error_json(HTTPStatus.BAD_REQUEST, "无效的文件名")
                    return
                downloads = parsed.query.find("download=1") >= 0
                if not target.exists():
                    self._send_error_json(HTTPStatus.NOT_FOUND, "导出文件不存在")
                    return
                ctype = MIME_OVERRIDES.get(target.suffix.lower()) or "application/octet-stream"
                headers = {"Cache-Control": "no-store"}
                if downloads:
                    headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{urllib.parse.quote(target.name)}"
                self._send_bytes(HTTPStatus.OK, target.read_bytes(), ctype, headers)
                return

            # Static files: "/" -> index.html, everything else under STATIC_DIR.
            rel = "index.html" if path in ("", "/") else path.lstrip("/")
            target = (STATIC_DIR / rel).resolve()
            static_root = STATIC_DIR.resolve()
            try:
                target.relative_to(static_root)
            except ValueError:
                self._send_error_json(HTTPStatus.FORBIDDEN, "禁止访问")
                return
            if target.is_dir():
                target = target / "index.html"
            self._serve_file(target)
        except Exception as exc:  # pragma: no cover - defensive top-level handler
            traceback.print_exc()
            self._send_error_json(HTTPStatus.INTERNAL_SERVER_ERROR, f"服务器内部错误：{exc}")

    # ----- POST ----- #

    def do_POST(self) -> None:  # noqa: N802
        try:
            parsed = urllib.parse.urlsplit(self.path)
            path = urllib.parse.unquote(parsed.path)
            if path == "/api/ai/chat":
                self._handle_ai_chat()
                return
            if path == "/api/ai/models":
                self._handle_ai_models()
                return

            try:
                payload = self._read_json()
            except ValueError as exc:
                self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
                return

            if path == "/api/import":
                self._handle_import(payload)
                return
            if path == "/api/export":
                try:
                    result = export_card_png(payload)
                except ValueError as exc:
                    self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
                    return
                self._send_json(HTTPStatus.OK, result)
                return
            if path == "/api/export-json":
                try:
                    result = export_card_json(payload)
                except ValueError as exc:
                    self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
                    return
                self._send_json(HTTPStatus.OK, result)
                return
            if path == "/api/library/save":
                try:
                    summary = save_library_record(payload)
                except ValueError as exc:
                    self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
                    return
                except Exception as exc:
                    traceback.print_exc()
                    self._send_error_json(HTTPStatus.INTERNAL_SERVER_ERROR, f"保存失败：{exc}")
                    return
                self._send_json(HTTPStatus.OK, {"ok": True, "item": summary})
                return
            if path == "/api/library/delete":
                try:
                    delete_library_record(str(payload.get("id") or ""))
                except (ValueError, FileNotFoundError) as exc:
                    self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
                    return
                self._send_json(HTTPStatus.OK, {"ok": True})
                return

            self._send_error_json(HTTPStatus.NOT_FOUND, "接口不存在")
        except Exception as exc:  # pragma: no cover
            traceback.print_exc()
            self._send_error_json(HTTPStatus.INTERNAL_SERVER_ERROR, f"服务器内部错误：{exc}")

    # ----- API handlers ----- #

    def _handle_import(self, payload: Dict[str, Any]) -> None:
        name = str(payload.get("filename") or "card")
        data = payload.get("data")
        if not isinstance(data, str) or not data:
            self._send_error_json(HTTPStatus.BAD_REQUEST, "缺少文件内容")
            return
        if data.startswith("data:"):
            _, _, data = data.partition(",")
        try:
            raw = base64.b64decode(data, validate=False)
        except (binascii.Error, ValueError):
            self._send_error_json(HTTPStatus.BAD_REQUEST, "文件内容不是有效的 base64 编码")
            return
        try:
            result = cardlib.import_card_bytes(name, raw)
        except ValueError as exc:
            self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
            return
        # Also return raw JSON (without extracted PNG cover) so the UI can show a preview.
        result["raw_json"] = json.dumps(result["card"], ensure_ascii=False, indent=2)
        self._send_json(HTTPStatus.OK, {"ok": True, **result})

    def _handle_ai_models(self) -> None:
        try:
            payload = self._read_json()
        except ValueError as exc:
            self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
            return
        config = payload.get("config") if isinstance(payload.get("config"), dict) else {}
        try:
            base = _normalize_ai_base(config.get("baseUrl"))
            api_key = str(config.get("apiKey") or "")
            provider = str(config.get("provider") or "").strip().lower()
            session_id = str(config.get("sessionId") or "") if (provider == "opencode-go" or "opencode.ai" in base) else ""
            req = urllib.request.Request(
                base + "/models",
                headers=_ai_headers(api_key, stream=False, session_id=session_id),
                method="GET",
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read()
            obj = json.loads(raw.decode("utf-8", errors="replace"))
            models: List[str] = []

            def _model_id(entry: Any) -> str:
                if isinstance(entry, str):
                    return entry
                if not isinstance(entry, dict):
                    return ""
                kind = str(entry.get("type") or "").strip().lower()
                if kind and kind not in ("chat", "language", "text", "llm", "model"):
                    return ""
                return str(entry.get("id") or entry.get("name") or "")

            data = obj.get("data") if isinstance(obj, dict) else None
            if isinstance(data, list):
                for entry in data:
                    mid = _model_id(entry)
                    if mid:
                        models.append(mid)
            elif isinstance(obj, dict) and isinstance(obj.get("models"), list):
                for entry in obj["models"]:
                    mid = _model_id(entry)
                    if mid:
                        models.append(mid)
            seen = set()
            unique = []
            for m in models:
                if m not in seen:
                    seen.add(m)
                    unique.append(m)
            self._send_json(HTTPStatus.OK, {"ok": True, "models": unique[:300]})
        except ValueError as exc:
            self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
            return
        except Exception as exc:
            self._send_error_json(HTTPStatus.BAD_GATEWAY, _extract_error_message(exc))
            return

    def _handle_ai_chat(self) -> None:
        try:
            payload = self._read_json()
        except ValueError as exc:
            self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
            return
        config = payload.get("config") if isinstance(payload.get("config"), dict) else {}
        messages = payload.get("messages")
        try:
            base = _normalize_ai_base(config.get("baseUrl"))
            api_key = str(config.get("apiKey") or "")
            provider = str(config.get("provider") or "").strip().lower()
            session_id = str(config.get("sessionId") or "") if (provider == "opencode-go" or "opencode.ai" in base) else ""
            body = _build_chat_payload(config, messages, stream=True)
        except ValueError as exc:
            self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
            return

        req = urllib.request.Request(
            base + "/chat/completions",
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers=_ai_headers(api_key, stream=True, session_id=session_id),
            method="POST",
        )
        try:
            upstream = urllib.request.urlopen(req, timeout=180)
        except Exception as exc:
            self._send_error_json(HTTPStatus.BAD_GATEWAY, _extract_error_message(exc))
            return

        try:
            content_type = (upstream.headers.get("Content-Type") or "").lower()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-transform")
            self.send_header("X-Accel-Buffering", "no")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True

            if "text/event-stream" in content_type:
                while True:
                    line = upstream.readline()
                    if not line:
                        break
                    try:
                        self.wfile.write(line)
                        self.wfile.flush()
                    except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
                        break
            else:
                raw = upstream.read()
                text = raw.decode("utf-8", errors="replace")
                content = ""
                try:
                    obj = json.loads(text)
                    choices = obj.get("choices") or []
                    if choices:
                        message = choices[0].get("message") or {}
                        content = message.get("content") or choices[0].get("text") or ""
                    elif obj.get("error"):
                        raise RuntimeError(str(obj["error"]))
                except json.JSONDecodeError:
                    raise RuntimeError(f"上游返回了无法解析的内容：{text[:200]}")
                self.wfile.write(_write_sse({"choices": [{"delta": {"content": content}}]}))
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()
        except Exception as exc:
            try:
                err = _write_sse({"error": {"message": _extract_error_message(exc)}})
                self.wfile.write(err)
                self.wfile.flush()
            except Exception:
                pass
        finally:
            try:
                upstream.close()
            except Exception:
                pass


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #


def _browser_log(message: str) -> None:
    """Append one diagnostic line for the auto-open path (frozen apps have no visible stderr)."""
    try:
        ensure_dirs()
        with (DATA_DIR / "browser-open.log").open("a", encoding="utf-8") as fh:
            fh.write(f"{now_iso()} {message}\n")
    except Exception:
        pass


def _watch_browser_process(proc: "subprocess.Popen", exe: Path) -> None:
    """Log whether the browser child survived its first seconds (diagnoses silent startup exits)."""
    def _run() -> None:
        try:
            code = proc.wait(timeout=4)
            _browser_log(f"browser pid={proc.pid} exited early code={code}")
        except subprocess.TimeoutExpired:
            _browser_log(f"browser pid={proc.pid} still running after 4s")
        except Exception as exc:
            _browser_log(f"browser watch failed: {exc!r}")

    threading.Thread(target=_run, daemon=True).start()


def _process_integrity_rid() -> Optional[int]:
    """Current process token integrity RID (0x1000=Low, 0x2000=Medium, 0x3000=High)."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class SID_AND_ATTRIBUTES(ctypes.Structure):
            _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", wintypes.DWORD)]

        class TOKEN_MANDATORY_LABEL(ctypes.Structure):
            _fields_ = [("Label", SID_AND_ATTRIBUTES)]

        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        advapi32.OpenProcessToken.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)
        ]
        advapi32.OpenProcessToken.restype = wintypes.BOOL
        advapi32.GetTokenInformation.argtypes = [
            wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        advapi32.GetTokenInformation.restype = wintypes.BOOL
        advapi32.GetSidSubAuthority.argtypes = [ctypes.c_void_p, wintypes.DWORD]
        advapi32.GetSidSubAuthority.restype = ctypes.POINTER(wintypes.DWORD)
        advapi32.GetSidSubAuthorityCount.argtypes = [ctypes.c_void_p]
        advapi32.GetSidSubAuthorityCount.restype = ctypes.POINTER(wintypes.BYTE)
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

        token = wintypes.HANDLE()
        if not advapi32.OpenProcessToken(
            kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)
        ):
            return None
        try:
            size = wintypes.DWORD(0)
            advapi32.GetTokenInformation(token, 25, None, 0, ctypes.byref(size))
            if not size.value:
                return None
            buf = ctypes.create_string_buffer(size.value)
            if not advapi32.GetTokenInformation(
                token, 25, buf, size.value, ctypes.byref(size)
            ):
                return None
            label = ctypes.cast(buf, ctypes.POINTER(TOKEN_MANDATORY_LABEL)).contents
            count = advapi32.GetSidSubAuthorityCount(label.Label.Sid).contents.value
            if not count:
                return None
            rid = advapi32.GetSidSubAuthority(label.Label.Sid, count - 1).contents.value
            return int(rid)
        finally:
            kernel32.CloseHandle(token)
    except Exception:
        return None


def open_app_window(url: str) -> bool:
    """Prefer a chromeless Edge/Chrome app window; fall back to the default browser."""
    _browser_log(f"open_app_window url={url} frozen={IS_FROZEN}")
    integrity = _process_integrity_rid()
    low_integrity = integrity is not None and integrity < 0x2000
    if os.name == "nt":
        roots = [
            os.environ.get("ProgramFiles(x86)"),
            os.environ.get("ProgramFiles"),
            os.environ.get("LOCALAPPDATA"),
        ]
        rel_paths = [
            ("Microsoft", "Edge", "Application", "msedge.exe"),
            ("Google", "Chrome", "Application", "chrome.exe"),
        ]
        for root in roots:
            if not root:
                continue
            for rel in rel_paths:
                exe = Path(root).joinpath(*rel)
                if exe.is_file():
                    try:
                        profile_dir = DATA_DIR / "browser-profile"
                        profile_dir.mkdir(parents=True, exist_ok=True)
                        args = [
                            str(exe),
                            f"--user-data-dir={profile_dir}",
                            "--no-first-run",
                            "--no-default-browser-check",
                            f"--app={url}",
                            "--window-size=1480,960",
                        ]
                        # Chromium cannot create its sandboxed renderer from a Low-integrity
                        # process (common when the app lives in a Low-labeled folder such as
                        # a sandboxed workspace); the window stays blank without this flag.
                        if low_integrity:
                            args.append("--no-sandbox")
                            _browser_log(
                                f"integrity=0x{integrity:04x} (Low): adding --no-sandbox"
                            )
                        proc = subprocess.Popen(
                            args,
                            stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                        )
                        _browser_log(f"started {exe} pid={proc.pid}")
                        _watch_browser_process(proc, exe)
                        return True
                    except Exception as exc:
                        _browser_log(f"failed {exe}: {exc!r}")
                        continue
        _browser_log("no app-mode browser found; falling back to webbrowser.open")
    try:
        ok = bool(webbrowser.open(url))
        _browser_log(f"webbrowser.open -> {ok}")
        return ok
    except Exception as exc:
        _browser_log(f"webbrowser.open failed: {exc!r}")
        return False


def _timer_open(url: str) -> None:
    try:
        open_app_window(url)
    except BaseException as exc:  # noqa: BLE001 - log timer-thread crashes
        _browser_log(f"timer callback crashed: {exc!r}")


def run(host: str, port: int, open_browser: bool) -> None:
    ensure_dirs()
    actual_port = find_free_port(host, port)
    httpd = ThreadingHTTPServer((host, actual_port), StudioHandler)
    httpd.daemon_threads = True
    url = f"http://{host}:{actual_port}"
    print("=" * 60)
    print(f"  {APP_NAME} v{APP_VERSION}")
    print(f"  界面地址 : {url}")
    print(f"  数据目录 : {DATA_DIR}")
    print("  按 Ctrl+C 停止服务")
    print("=" * 60, flush=True)
    if open_browser:
        print("  正在打开浏览器窗口…", flush=True)
        threading.Timer(0.7, _timer_open, args=(url,)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n正在关闭服务…")
    finally:
        httpd.server_close()


def _ensure_utf8_stdio() -> None:
    """Keep console output readable and crash-free on non-Chinese Windows codepages."""
    for stream in (sys.stdout, sys.stderr):
        if stream is None or not hasattr(stream, "reconfigure"):
            continue
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def main(argv: Optional[List[str]] = None) -> int:
    _ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description=f"{APP_NAME} local server")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址，默认仅本机访问")
    parser.add_argument("--port", type=int, default=8765, help="监听端口，默认 8765")
    parser.add_argument("--open", action="store_true", help="启动后自动打开浏览器")
    parser.add_argument("--no-open", action="store_true", help="启动后不打开浏览器")
    args = parser.parse_args(argv)
    if PILLOW_VERSION == "missing":
        print("缺少 Pillow 依赖。请使用安装了 Pillow 的 Python 运行，或执行：")
        print("  py -3.12 -m pip install Pillow")
        return 1
    open_browser = args.open or (not args.no_open and (IS_FROZEN or sys.stdout.isatty()))
    try:
        run(args.host, args.port, open_browser)
    except OSError as exc:
        print(f"启动失败：{exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
