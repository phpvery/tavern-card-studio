# -*- coding: utf-8 -*-
"""Character-card core for Tavern Card Studio.

Pure functions for importing, normalising, validating and exporting
SillyTavern-compatible character cards (V1/V2/V3 JSON and PNG).
"""
from __future__ import annotations

import base64
import binascii
import copy
import io
import json
import random
import re
import struct
import time
import zlib
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps, PngImagePlugin

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

# Pillow 7.x (shipped with some Python 3.8 environments) predates Resampling,
# textbbox and rounded_rectangle. Keep the exporter working on both generations.
try:
    _LANCZOS = Image.Resampling.LANCZOS
except AttributeError:  # Pillow < 9.1
    _LANCZOS = getattr(Image, "LANCZOS", getattr(Image, "ANTIALIAS", 1))


def _text_bbox(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont) -> Tuple[int, int, int, int]:
    if hasattr(draw, "textbbox"):
        return draw.textbbox((0, 0), text, font=font)
    try:
        width, height = draw.textsize(text, font=font)
    except Exception:
        width, height = font.getsize(text)
    return (0, 0, int(width), int(height))


def _rounded_outline(
    draw: ImageDraw.ImageDraw,
    box: Tuple[float, float, float, float],
    radius: int,
    outline: Tuple[int, int, int, int],
    width: int = 1,
) -> None:
    if hasattr(draw, "rounded_rectangle"):
        draw.rounded_rectangle(box, radius=radius, outline=outline, width=width)
        return
    x0, y0, x1, y1 = (int(round(v)) for v in box)
    r = max(0, min(int(radius), (x1 - x0) // 2, (y1 - y0) // 2))
    if r <= 0:
        draw.rectangle((x0, y0, x1, y1), outline=outline, width=width)
        return
    draw.line((x0 + r, y0, x1 - r, y0), fill=outline, width=width)
    draw.line((x0 + r, y1, x1 - r, y1), fill=outline, width=width)
    draw.line((x0, y0 + r, x0, y1 - r), fill=outline, width=width)
    draw.line((x1, y0 + r, x1, y1 - r), fill=outline, width=width)
    d = 2 * r
    draw.arc((x0, y0, x0 + d, y0 + d), 180, 270, fill=outline, width=width)
    draw.arc((x1 - d, y0, x1, y0 + d), 270, 360, fill=outline, width=width)
    draw.arc((x0, y1 - d, x0 + d, y1), 90, 180, fill=outline, width=width)
    draw.arc((x1 - d, y1 - d, x1, y1), 0, 90, fill=outline, width=width)

V2_ORDER = [
    "name",
    "description",
    "personality",
    "scenario",
    "first_mes",
    "mes_example",
    "creator_notes",
    "system_prompt",
    "post_history_instructions",
    "alternate_greetings",
    "character_book",
    "tags",
    "creator",
    "character_version",
    "extensions",
]

V3_ONLY_KEYS = [
    "nickname",
    "group_only_greetings",
    "creator_notes_multilingual",
    "source",
    "assets",
    "creation_date",
    "modification_date",
]

TEXT_FIELDS = [
    "name",
    "description",
    "personality",
    "scenario",
    "first_mes",
    "mes_example",
    "creator_notes",
    "system_prompt",
    "post_history_instructions",
    "creator",
    "character_version",
]


def _as_text(value: Any, default: str = "") -> str:
    if value is None:
        return default
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float, bool)):
        return str(value)
    return default


def _as_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("true", "1", "yes", "on"):
            return True
        if low in ("false", "0", "no", "off", ""):
            return False
    return default


def _as_int(value: Any, default: Optional[int] = None) -> Optional[int]:
    if value is None or value == "":
        return default
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _as_str_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        parts = re.split(r"[,，\n]", value)
        return [p.strip() for p in parts if p.strip()]
    if isinstance(value, (list, tuple)):
        out: List[str] = []
        for item in value:
            if item is None:
                continue
            text = item if isinstance(item, str) else str(item)
            text = text.strip()
            if text:
                out.append(text)
        return out
    return []


def default_depth_prompt() -> Dict[str, Any]:
    return {"prompt": "", "depth": 4, "role": "system"}


def default_extensions() -> Dict[str, Any]:
    return {
        "talkativeness": "0.5",
        "fav": False,
        "depth_prompt": default_depth_prompt(),
    }


def blank_card() -> Dict[str, Any]:
    return {
        "name": "",
        "description": "",
        "personality": "",
        "scenario": "",
        "first_mes": "",
        "mes_example": "",
        "creator_notes": "",
        "system_prompt": "",
        "post_history_instructions": "",
        "alternate_greetings": [],
        "character_book": None,
        "tags": [],
        "creator": "",
        "character_version": "",
        "extensions": default_extensions(),
    }


def normalize_extensions(ext: Any) -> Dict[str, Any]:
    out = copy.deepcopy(ext) if isinstance(ext, dict) else {}
    raw_talk = out.get("talkativeness", "0.5")
    try:
        talk = float(raw_talk)
    except (TypeError, ValueError):
        talk = 0.5
    talk = max(0.0, min(1.0, talk))
    out["talkativeness"] = f"{talk:.2f}".rstrip("0").rstrip(".") or "0"
    out["fav"] = _as_bool(out.get("fav", False))

    depth = out.get("depth_prompt")
    if not isinstance(depth, dict):
        depth = {}
    role = _as_text(depth.get("role", "system"), "system").lower()
    if role not in ("system", "user", "assistant"):
        role = "system"
    depth_value = _as_int(depth.get("depth", 4), 4)
    if depth_value is None:
        depth_value = 4
    depth_value = max(0, min(100, depth_value))
    depth_out = copy.deepcopy(depth)
    depth_out.update(
        {
            "prompt": _as_text(depth.get("prompt", "")),
            "depth": depth_value,
            "role": role,
        }
    )
    out["depth_prompt"] = depth_out
    return out


def normalize_entry(entry: Any, index: int) -> Dict[str, Any]:
    e = copy.deepcopy(entry) if isinstance(entry, dict) else {}
    keys = e.get("keys")
    if keys is None:
        keys = e.get("key", [])
    secondary = e.get("secondary_keys")
    if secondary is None:
        secondary = e.get("keysecondary", [])

    position = _as_text(e.get("position", "before_char"), "before_char")
    if position not in ("before_char", "after_char"):
        position = "before_char"

    ext = e.get("extensions")
    if not isinstance(ext, dict):
        ext = {}

    order = _as_int(e.get("insertion_order"), None)
    if order is None:
        order = _as_int(e.get("order", 100), 100)
    entry_id = _as_int(e.get("id"), index)
    if entry_id is None:
        entry_id = index

    case_sensitive = e.get("case_sensitive")
    if case_sensitive is None:
        # SillyTavern stores this flag under extensions in older exports.
        case_sensitive = ext.get("case_sensitive", False)

    out = e
    out.update(
        {
            "id": entry_id,
            "keys": _as_str_list(keys),
            "secondary_keys": _as_str_list(secondary),
            "comment": _as_text(e.get("comment", e.get("name", ""))),
            "content": _as_text(e.get("content", "")),
            "constant": _as_bool(e.get("constant", False)),
            "selective": _as_bool(e.get("selective", True), True),
            "insertion_order": order if order is not None else 100,
            "enabled": _as_bool(e.get("enabled", True), True),
            "position": position,
            "case_sensitive": _as_bool(case_sensitive, False),
            "extensions": ext,
        }
    )
    out.pop("key", None)
    out.pop("keysecondary", None)
    out.pop("name", None)
    out.pop("order", None)
    return out


def empty_book() -> Dict[str, Any]:
    return {
        "name": "",
        "description": "",
        "scan_depth": None,
        "token_budget": None,
        "recursive_scanning": False,
        "extensions": {},
        "entries": [],
    }


def normalize_character_book(book: Any) -> Optional[Dict[str, Any]]:
    if isinstance(book, list):
        book = {"entries": book}
    if not isinstance(book, dict):
        return None
    out = copy.deepcopy(book)
    entries = out.get("entries", [])
    if isinstance(entries, dict):
        entries = list(entries.values())
    if not isinstance(entries, list):
        entries = []
    normalized_entries: List[Dict[str, Any]] = []
    for idx, entry in enumerate(entries):
        if isinstance(entry, dict):
            normalized_entries.append(normalize_entry(entry, idx))
    out["entries"] = normalized_entries
    out["name"] = _as_text(out.get("name", ""))
    out["description"] = _as_text(out.get("description", ""))
    out["scan_depth"] = _as_int(out.get("scan_depth"), None)
    out["token_budget"] = _as_int(out.get("token_budget"), None)
    out["recursive_scanning"] = _as_bool(out.get("recursive_scanning", False))
    if not isinstance(out.get("extensions"), dict):
        out["extensions"] = {}
    return out


def book_has_content(book: Any) -> bool:
    if not isinstance(book, dict):
        return False
    entries = book.get("entries")
    if isinstance(entries, list) and len(entries) > 0:
        return True
    return bool(_as_text(book.get("name", "")).strip() or _as_text(book.get("description", "")).strip())


def normalize_card(raw: Any) -> Dict[str, Any]:
    """Accept V1/V2/V3 card roots or a bare data object and return full data."""
    if not isinstance(raw, dict):
        raise ValueError("角色卡必须是一个 JSON 对象")

    src: Dict[str, Any]
    if isinstance(raw.get("data"), dict) and (
        "spec" in raw or "spec_version" in raw or "name" not in raw
    ):
        src = copy.deepcopy(raw["data"])
    else:
        src = copy.deepcopy(raw)

    out: Dict[str, Any] = {}
    for field in TEXT_FIELDS:
        out[field] = _as_text(src.get(field, ""))
    out["tags"] = _as_str_list(src.get("tags", []))
    out["alternate_greetings"] = _as_str_list(src.get("alternate_greetings", []))
    out["character_book"] = normalize_character_book(src.get("character_book"))
    out["extensions"] = normalize_extensions(src.get("extensions"))

    # Preserve unknown/custom and V3 top-level fields so round-trips never lose data.
    for key, value in src.items():
        if key not in out:
            out[key] = copy.deepcopy(value)

    if "nickname" in out:
        out["nickname"] = _as_text(out.get("nickname", ""))
    if "group_only_greetings" in out:
        out["group_only_greetings"] = _as_str_list(out.get("group_only_greetings", []))
    if "creator_notes_multilingual" in out and not isinstance(out.get("creator_notes_multilingual"), dict):
        out["creator_notes_multilingual"] = {}
    if "source" in out and not isinstance(out.get("source"), list):
        out["source"] = []
    if "assets" in out and not isinstance(out.get("assets"), list):
        out["assets"] = []
    for ts in ("creation_date", "modification_date"):
        if ts in out:
            out[ts] = _as_int(out.get(ts), None)
    return out


def build_export_card(card: Dict[str, Any], fmt: str = "v2") -> Dict[str, Any]:
    """Build a spec-shaped card object. fmt is 'v2' or 'v3'."""
    normalized = normalize_card(card)
    fmt = (fmt or "v2").lower()
    if fmt not in ("v2", "v3"):
        raise ValueError("导出格式仅支持 v2 或 v3")

    extras = {k: v for k, v in normalized.items() if k not in V2_ORDER and k not in V3_ONLY_KEYS}
    data: Dict[str, Any] = {}
    for key in V2_ORDER:
        if key == "character_book":
            book = normalized.get("character_book")
            if book_has_content(book):
                data[key] = normalize_character_book(book)
            continue
        if key in ("alternate_greetings", "tags"):
            data[key] = list(normalized.get(key, []))
        elif key == "extensions":
            data[key] = normalize_extensions(normalized.get("extensions"))
        else:
            data[key] = _as_text(normalized.get(key, ""))

    if fmt == "v3":
        now = int(time.time())
        data["nickname"] = _as_text(normalized.get("nickname", ""))
        data["group_only_greetings"] = _as_str_list(normalized.get("group_only_greetings", []))
        ml = normalized.get("creator_notes_multilingual")
        data["creator_notes_multilingual"] = copy.deepcopy(ml) if isinstance(ml, dict) else {}
        source = normalized.get("source")
        data["source"] = copy.deepcopy(source) if isinstance(source, list) else []
        assets = normalized.get("assets")
        data["assets"] = copy.deepcopy(assets) if isinstance(assets, list) else []
        created = _as_int(normalized.get("creation_date"), None) or now
        modified = _as_int(normalized.get("modification_date"), None) or now
        data["creation_date"] = created
        data["modification_date"] = max(modified, created)
        data.update(extras)
        return {"spec": "chara_card_v3", "spec_version": "3.0", "data": data}

    data.update(extras)
    return {"spec": "chara_card_v2", "spec_version": "2.0", "data": data}


def analyze_card(card: Dict[str, Any]) -> Dict[str, Any]:
    data = normalize_card(card)
    errors: List[str] = []
    warnings: List[str] = []
    suggestions: List[str] = []

    name = data["name"].strip()
    if not name:
        errors.append("缺少角色名称")
    if len(name) > 80:
        warnings.append("角色名称超过 80 个字符，部分前端可能截断显示")
    if not data["description"].strip():
        warnings.append("角色描述为空，AI 很难稳定扮演这个角色")
    if not data["first_mes"].strip():
        warnings.append("开场白为空，载入酒馆后不会自动发出第一条消息")
    if not data["personality"].strip():
        suggestions.append("补充「性格」能让模型的对白更稳定")
    if not data["scenario"].strip():
        suggestions.append("补充「场景」可以固定故事发生的时间与地点")
    if not data["mes_example"].strip():
        suggestions.append("添加对话示例可以校准角色的说话风格")
    if not data["tags"]:
        suggestions.append("添加标签，方便在酒馆里检索这张卡")
    if not data["creator_notes"].strip():
        suggestions.append("写一段作者的话，告诉使用者如何游玩这张卡")
    if not data["creator"].strip():
        suggestions.append("填写作者署名")
    book = data.get("character_book")
    if isinstance(book, dict):
        entries = book.get("entries") or []
        for idx, entry in enumerate(entries, 1):
            if not entry.get("enabled", True):
                continue
            if not entry.get("keys") and not entry.get("constant"):
                warnings.append(f"世界书第 {idx} 条未设置触发关键词，也不是常驻条目")
            if not entry.get("content", "").strip():
                warnings.append(f"世界书第 {idx} 条内容为空")
        if any(not e.get("comment") for e in entries):
            suggestions.append("给世界书条目起个标题，修改时更好找")
    for idx, greeting in enumerate(data["alternate_greetings"], 1):
        if not greeting.strip():
            warnings.append(f"备用开场白第 {idx} 条为空")

    corpus = "\n".join(
        [
            data["description"],
            data["personality"],
            data["scenario"],
            data["first_mes"],
            data["mes_example"],
            data["system_prompt"],
            data["post_history_instructions"],
            data["extensions"].get("depth_prompt", {}).get("prompt", ""),
        ]
        + data["alternate_greetings"]
        + [
            e.get("content", "")
            for e in ((book or {}).get("entries") or [])
            if isinstance(e, dict)
        ]
    )
    stats = {
        "chars": count_chars(corpus),
        "tokens": estimate_tokens(corpus),
        "alternate_greetings": len([g for g in data["alternate_greetings"] if g.strip()]),
        "lore_entries": len(((book or {}).get("entries") or [])),
        "lore_active": len([e for e in ((book or {}).get("entries") or []) if e.get("enabled", True)]),
        "tags": len(data["tags"]),
    }

    checks = [
        bool(name),
        bool(data["description"].strip()),
        bool(data["personality"].strip()),
        bool(data["scenario"].strip()),
        bool(data["first_mes"].strip()),
        bool(data["mes_example"].strip()),
        bool(data["tags"]),
        bool(data["creator_notes"].strip()),
        bool(data["creator"].strip()),
        bool(data["system_prompt"].strip() or data["post_history_instructions"].strip()),
    ]
    score = int(round(100 * sum(1 for c in checks if c) / len(checks)))
    if not name:
        score = min(score, 40)
    elif not data["description"].strip() or not data["first_mes"].strip():
        score = min(score, 72)

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "suggestions": suggestions,
        "score": score,
        "stats": stats,
    }


def count_chars(text: str) -> int:
    return len(text or "")


def estimate_tokens(text: str) -> int:
    """A rough bilingual token estimate, for UI feedback only."""
    if not text:
        return 0
    cjk = len(re.findall(r"[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]", text))
    rest = re.sub(r"[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]", " ", text)
    latin_words = len(re.findall(r"[A-Za-z0-9_']+", rest))
    other = len(re.sub(r"\s+", "", re.sub(r"[A-Za-z0-9_']+", " ", rest)))
    return int(round(cjk * 0.92 + latin_words * 1.28 + other * 0.55))


# --------------------------------------------------------------------------- #
# PNG text chunks
# --------------------------------------------------------------------------- #


def iter_png_chunks(data: bytes) -> Iterable[Tuple[str, bytes]]:
    if not isinstance(data, (bytes, bytearray)) or bytes(data[:8]) != PNG_SIGNATURE:
        raise ValueError("不是有效的 PNG 文件")
    pos = 8
    total = len(data)
    while pos + 8 <= total:
        length, ctype_raw = struct.unpack(">I4s", data[pos : pos + 8])
        pos += 8
        end = pos + length
        if end + 4 > total:
            raise ValueError("PNG 数据块不完整，文件可能已损坏")
        payload = bytes(data[pos:end])
        pos = end + 4  # skip CRC
        yield ctype_raw.decode("latin-1"), payload


def decode_png_text_chunks(data: bytes) -> Dict[str, str]:
    chunks: Dict[str, str] = {}
    for ctype, payload in iter_png_chunks(data):
        try:
            if ctype == "tEXt":
                key, _, text = payload.partition(b"\x00")
                chunks[key.decode("latin-1")] = _decode_text_bytes(text)
            elif ctype == "zTXt":
                key, _, rest = payload.partition(b"\x00")
                if len(rest) < 2:
                    continue
                compression_method = rest[0]
                if compression_method != 0:
                    continue
                raw = zlib.decompress(rest[1:])
                chunks[key.decode("latin-1")] = _decode_text_bytes(raw)
            elif ctype == "iTXt":
                key, _, rest = payload.partition(b"\x00")
                if len(rest) < 2:
                    continue
                comp_flag = rest[0]
                comp_method = rest[1]
                rest = rest[2:]
                _lang, _, rest = rest.partition(b"\x00")
                _translated, _, text = rest.partition(b"\x00")
                if comp_flag == 1:
                    if comp_method != 0:
                        continue
                    text = zlib.decompress(text)
                chunks[key.decode("latin-1")] = text.decode("utf-8", errors="replace")
        except (zlib.error, UnicodeDecodeError):
            continue
    return chunks


def _decode_text_bytes(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1", errors="replace")


def _decode_card_payload(payload: str) -> Dict[str, Any]:
    text = payload.strip()
    if not text:
        raise ValueError("角色卡数据为空")
    candidates = [text]
    compact = re.sub(r"\s+", "", text)
    # Base64 payloads occasionally arrive with a data-URL prefix or missing padding.
    if compact.startswith("data:"):
        compact = compact.split(",", 1)[-1]
    padded = compact + "=" * (-len(compact) % 4)
    candidates.append(padded)
    last_error: Optional[Exception] = None
    for idx, candidate in enumerate(candidates):
        try:
            raw = base64.b64decode(candidate, validate=(idx == 1))
            decoded = raw.decode("utf-8-sig")
            obj = json.loads(decoded)
            if isinstance(obj, dict):
                return obj
            raise ValueError("角色卡数据不是 JSON 对象")
        except (ValueError, binascii.Error, UnicodeDecodeError, json.JSONDecodeError) as exc:
            last_error = exc
    raise ValueError(f"无法解析角色卡数据：{last_error}")


def extract_card_from_png(data: bytes) -> Dict[str, Any]:
    chunks = decode_png_text_chunks(data)
    found_format = None
    payload = None
    for key in ("ccv3", "chara"):
        if key in chunks:
            payload = chunks[key]
            found_format = key
            break
    if payload is None:
        raise ValueError("这张 PNG 里没有找到角色卡数据（chara / ccv3 元数据块）")
    obj = _decode_card_payload(payload)
    raw_spec = _as_text(obj.get("spec", ""))
    return {
        "card": normalize_card(obj),
        "source_format": "v3" if found_format == "ccv3" else ("v2" if raw_spec == "chara_card_v2" else "v1"),
        "chunks": sorted(chunks.keys()),
    }


def import_card_bytes(filename: str, raw: bytes) -> Dict[str, Any]:
    if not raw:
        raise ValueError("文件为空")
    lower = (filename or "").lower()
    if raw[:8] == PNG_SIGNATURE:
        result = extract_card_from_png(raw)
        result["filename"] = filename
        return result
    # JSON (tolerate UTF-8 BOM)
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("仅支持 PNG 角色卡或 UTF-8 编码的 JSON 文件") from exc
    text = text.strip()
    if not text:
        raise ValueError("文件为空")
    try:
        obj = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON 解析失败：第 {exc.lineno} 行第 {exc.colno} 列，{exc.msg}") from exc
    if not isinstance(obj, dict):
        raise ValueError("JSON 根节点必须是对象")
    if isinstance(obj.get("data"), dict) and "spec" in obj:
        source_format = "v3" if "3" in _as_text(obj.get("spec", "")) else "v2"
    else:
        source_format = "v2" if "character_book" in obj or "extensions" in obj else "v1"
    return {
        "card": normalize_card(obj),
        "source_format": source_format,
        "filename": filename,
    }


# --------------------------------------------------------------------------- #
# Avatar handling and default cover
# --------------------------------------------------------------------------- #


def parse_data_url(data_url: Any) -> Optional[bytes]:
    if not data_url:
        return None
    if not isinstance(data_url, str):
        raise ValueError("封面数据格式无效")
    if not data_url.startswith("data:") or "," not in data_url:
        raise ValueError("封面数据必须是 data URL")
    header, _, body = data_url.partition(",")
    if ";base64" not in header:
        raise ValueError("封面数据必须使用 base64 编码")
    try:
        raw = base64.b64decode(body, validate=False)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("封面图片 base64 解码失败") from exc
    if not raw:
        raise ValueError("封面图片为空")
    if len(raw) > 24 * 1024 * 1024:
        raise ValueError("封面图片超过 24MB，请先压缩后再上传")
    return raw


def open_avatar_image(raw: bytes) -> Image.Image:
    try:
        img = Image.open(io.BytesIO(raw))
        img.load()
    except Exception as exc:  # Pillow raises several different error types
        raise ValueError("无法识别封面图片，请使用 PNG / JPG / WebP") from exc
    img = ImageOps.exif_transpose(img)
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
    max_side = 2048
    if max(img.size) > max_side:
        img.thumbnail((max_side, max_side), _LANCZOS)
    return img


def _find_font(candidates: List[str], size: int) -> ImageFont.ImageFont:
    for candidate in candidates:
        try:
            if Path(candidate).exists():
                return ImageFont.truetype(candidate, size=size)
        except OSError:
            continue
    for fallback in (
        "C:/Windows/Fonts/msyhbd.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "C:/Windows/Fonts/georgiab.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/System/Library/Fonts/PingFang.ttc",
    ):
        try:
            if Path(fallback).exists():
                return ImageFont.truetype(fallback, size=size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)  # Pillow >= 10.1
    except TypeError:
        return ImageFont.load_default()


def _vertical_gradient(size: Tuple[int, int], top: Tuple[int, int, int], bottom: Tuple[int, int, int]) -> Image.Image:
    width, height = size
    base = Image.new("RGB", (1, height))
    pixels = base.load()
    for y in range(height):
        t = y / max(1, height - 1)
        pixels[0, y] = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
    return base.resize((width, height))


def make_default_cover(name: str = "", width: int = 768, height: int = 1024) -> Image.Image:
    """Generate an atmospheric default card cover with the character's initial."""
    name = (name or "").strip()
    seed = zlib.crc32(name.encode("utf-8")) & 0xFFFFFFFF
    rng = random.Random(seed)

    top = (44, 28, 22)
    bottom = (14, 11, 10)
    img = _vertical_gradient((width, height), top, bottom).convert("RGB")

    # Warm lantern glow, upper right.
    glow = Image.new("RGB", (width, height), (0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    cx = int(width * (0.68 + rng.uniform(-0.06, 0.06)))
    cy = int(height * 0.24)
    radius = int(width * 0.38)
    gdraw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=(178, 108, 46))
    glow = glow.filter(ImageFilter.GaussianBlur(int(width * 0.18)))
    img = ImageChops.screen(img, glow)

    # Cool ink shadow lower left for depth.
    shade = Image.new("RGB", (width, height), (0, 0, 0))
    sdraw = ImageDraw.Draw(shade)
    sdraw.ellipse((-int(width * 0.4), int(height * 0.58), int(width * 0.5), int(height * 1.25)), fill=(38, 52, 64))
    shade = shade.filter(ImageFilter.GaussianBlur(int(width * 0.2)))
    img = ImageChops.screen(img, shade)

    # Stars / dust motes.
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    for _ in range(70):
        x = rng.randint(int(width * 0.05), int(width * 0.95))
        y = rng.randint(int(height * 0.04), int(height * 0.62))
        r = rng.choice([1, 1, 1, 2])
        alpha = rng.randint(30, 120)
        odraw.ellipse((x - r, y - r, x + r, y + r), fill=(240, 214, 170, alpha))

    # Fine gold frame + corner marks.
    margin = int(width * 0.055)
    gold = (217, 160, 91)
    _rounded_outline(
        odraw,
        (margin, margin, width - margin, height - margin),
        radius=int(width * 0.035),
        outline=gold + (90,),
        width=2,
    )
    inner = margin + 16
    _rounded_outline(
        odraw,
        (inner, inner, width - inner, height - inner),
        radius=int(width * 0.025),
        outline=gold + (38,),
        width=1,
    )
    tick = 46
    for (x0, y0, sx, sy) in (
        (margin + 26, margin + 26, 1, 1),
        (width - margin - 26, margin + 26, -1, 1),
        (margin + 26, height - margin - 26, 1, -1),
        (width - margin - 26, height - margin - 26, -1, -1),
    ):
        odraw.line((x0, y0, x0 + sx * tick, y0), fill=gold + (150,), width=2)
        odraw.line((x0, y0, x0, y0 + sy * tick), fill=gold + (150,), width=2)

    # Monogram / initial.
    initials = _initials_for(name)
    font_candidates = [
        "C:/Windows/Fonts/georgiab.ttf",
        "C:/Windows/Fonts/timesbd.ttf",
        "C:/Windows/Fonts/msyhbd.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
        "/System/Library/Fonts/Supplemental/Georgia Bold.ttf",
    ]
    big_font = _find_font(font_candidates, int(width * 0.34))
    bbox = _text_bbox(odraw, initials, big_font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    tx = (width - tw) // 2 - bbox[0]
    ty = int(height * 0.42) - th // 2 - bbox[1]
    odraw.text((tx + 5, ty + 7), initials, font=big_font, fill=(0, 0, 0, 120))
    odraw.text((tx, ty), initials, font=big_font, fill=(244, 228, 203, 235))

    # Divider.
    line_y = int(height * 0.67)
    odraw.line((width * 0.36, line_y, width * 0.64, line_y), fill=gold + (150,), width=2)
    odraw.ellipse((width / 2 - 5, line_y - 5, width / 2 + 5, line_y + 5), fill=gold + (200,))

    # Footer title.
    title = name[:18] + ("…" if len(name) > 18 else "") if name else "未命名角色"
    title_font = _find_font(
        ["C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simsun.ttc", "C:/Windows/Fonts/simhei.ttf"],
        int(width * 0.052),
    )
    tb = _text_bbox(odraw, title, title_font)
    odraw.text(((width - (tb[2] - tb[0])) / 2 - tb[0], int(height * 0.70)), title, font=title_font, fill=(238, 224, 204, 230))
    tag_font = _find_font(
        ["C:/Windows/Fonts/georgia.ttf", "C:/Windows/Fonts/times.ttf", "C:/Windows/Fonts/msyh.ttc"],
        int(width * 0.024),
    )
    tag_text = "TAVERN  CHARACTER  CARD"
    _draw_tracked_text(odraw, (width / 2, int(height * 0.82)), tag_text, tag_font, gold + (185,), tracking=4)

    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    return img


def _initials_for(name: str) -> str:
    clean = re.sub(r"\s+", " ", name).strip()
    if not clean:
        return "T"
    cjk = re.findall(r"[\u3400-\u9fff]", clean)
    if cjk:
        return "".join(cjk[:1])
    parts = [p for p in re.split(r"[\s_\-·.]+", clean) if p]
    if len(parts) >= 2:
        return (parts[0][0] + parts[1][0]).upper()
    return clean[:1].upper()


def _draw_tracked_text(draw: ImageDraw.ImageDraw, center: Tuple[float, float], text: str, font: ImageFont.ImageFont, fill: Tuple[int, int, int, int], tracking: int = 3) -> None:
    widths = []
    for ch in text:
        bbox = _text_bbox(draw, ch, font)
        widths.append(bbox[2] - bbox[0])
    total = sum(widths) + tracking * max(0, len(text) - 1)
    x = center[0] - total / 2
    bbox_all = _text_bbox(draw, text, font)
    y = center[1] - (bbox_all[3] - bbox_all[1]) / 2 - bbox_all[1]
    for ch, w in zip(text, widths):
        draw.text((x, y), ch, font=font, fill=fill)
        x += w + tracking


def _avatar_from_data_url(data_url: Any, name: str) -> Image.Image:
    raw = parse_data_url(data_url)
    if raw is None:
        return make_default_cover(name)
    return open_avatar_image(raw)


def render_card_png(card: Dict[str, Any], fmt: str = "v2", avatar_data_url: Any = None) -> Tuple[bytes, Dict[str, Any]]:
    normalized = normalize_card(card)
    fmt = (fmt or "v2").lower()
    export_obj = build_export_card(normalized, fmt)
    v2_obj = build_export_card(normalized, "v2")

    image = _avatar_from_data_url(avatar_data_url, normalized.get("name", ""))

    info = PngImagePlugin.PngInfo()
    info.add_text("chara", base64.b64encode(json.dumps(v2_obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).decode("ascii"))
    if fmt == "v3":
        info.add_text("ccv3", base64.b64encode(json.dumps(export_obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).decode("ascii"))

    buffer = io.BytesIO()
    if image.mode not in ("RGB", "RGBA"):
        image = image.convert("RGBA")
    image.save(buffer, format="PNG", pnginfo=info, optimize=False)
    png_bytes = buffer.getvalue()

    # Verify the bytes we are about to hand out actually decode back to the card.
    check = extract_card_from_png(png_bytes)
    if check["card"].get("name", "") != normalized.get("name", ""):
        raise ValueError("导出校验失败：PNG 内嵌数据与角色卡不一致")
    return png_bytes, export_obj


# --------------------------------------------------------------------------- #
# File-system helpers
# --------------------------------------------------------------------------- #


def safe_stem(name: str, fallback: str = "character") -> str:
    text = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "", (name or "").strip())
    text = re.sub(r"\s+", "_", text).strip("._ ")
    # Keep CJK and word characters; collapse everything else.
    text = re.sub(r"[^\w\u3400-\u9fff\-]+", "-", text, flags=re.UNICODE).strip("-_")
    text = text[:60]
    return text or fallback


def load_card_file(path: Path) -> Dict[str, Any]:
    raw = path.read_bytes()
    result = import_card_bytes(path.name, raw)
    return result["card"]
