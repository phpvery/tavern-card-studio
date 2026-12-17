# -*- coding: utf-8 -*-
"""Unit tests for Tavern Card Studio's card format layer."""
import json
import unittest

import cardlib


def sample_card():
    card = cardlib.blank_card()
    card["name"] = "测试角色 · 雾港"
    card["description"] = "一个用于单元测试的角色。"
    card["personality"] = "冷静，克制。"
    card["scenario"] = "雾港的钟楼。"
    card["first_mes"] = "「你迟到了。」"
    card["mes_example"] = "<START>\n{{user}}: 你好\n{{char}}: 嗯。"
    card["creator"] = "tester"
    card["creator_notes"] = "备注"
    card["tags"] = ["悬疑", "测试"]
    card["alternate_greetings"] = ["第二种开场。"]
    card["system_prompt"] = "保持角色。"
    card["post_history_instructions"] = "不要跳出角色。"
    card["character_book"] = {
        "name": "测试世界书",
        "entries": [{
            "keys": ["钟楼", "钟声"],
            "secondary_keys": [],
            "content": "钟楼在午夜敲响。",
            "enabled": True,
            "insertion_order": 100,
            "position": "before_char",
            "constant": False,
            "selective": False,
            "case_sensitive": False,
            "comment": "钟楼条目"
        }]
    }
    card["extensions"] = {"depth_prompt": {"prompt": "保持氛围。", "depth": 4, "role": "system"}}
    return card


class ExportFormatTests(unittest.TestCase):
    def test_v2_export_shape(self):
        out = cardlib.build_export_card(sample_card(), "v2")
        self.assertEqual(out["spec"], "chara_card_v2")
        self.assertEqual(out["spec_version"], "2.0")
        data = out["data"]
        self.assertEqual(data["name"], "测试角色 · 雾港")
        self.assertEqual(data["creator"], "tester")
        self.assertEqual(data["tags"], ["悬疑", "测试"])
        self.assertEqual(data["alternate_greetings"], ["第二种开场。"])
        self.assertEqual(data["character_book"]["entries"][0]["keys"], ["钟楼", "钟声"])
        self.assertNotIn("nickname", data)
        self.assertEqual(data["extensions"]["depth_prompt"]["depth"], 4)

    def test_v3_export_adds_v3_fields(self):
        card = sample_card()
        card["nickname"] = "阿雾"
        card["group_only_greetings"] = ["群聊开场。"]
        out = cardlib.build_export_card(card, "v3")
        self.assertEqual(out["spec"], "chara_card_v3")
        self.assertEqual(out["spec_version"], "3.0")
        data = out["data"]
        self.assertEqual(data["nickname"], "阿雾")
        self.assertEqual(data["group_only_greetings"], ["群聊开场。"])
        self.assertIsInstance(data["creation_date"], int)
        self.assertIsInstance(data["modification_date"], int)
        self.assertGreaterEqual(data["modification_date"], data["creation_date"])
        self.assertEqual(data["creator_notes_multilingual"], {})
        self.assertEqual(data["assets"], [])

    def test_invalid_export_format(self):
        with self.assertRaises(ValueError):
            cardlib.build_export_card(sample_card(), "v9")

    def test_import_v1_v2_v3_json(self):
        v1 = {"name": "旧卡", "description": "v1 描述", "personality": "安静"}
        res1 = cardlib.import_card_bytes("v1.json", json.dumps(v1).encode("utf-8"))
        self.assertEqual(res1["source_format"], "v1")
        self.assertEqual(res1["card"]["name"], "旧卡")
        self.assertEqual(res1["card"]["description"], "v1 描述")

        v2 = cardlib.build_export_card(sample_card(), "v2")
        res2 = cardlib.import_card_bytes("v2.json", json.dumps(v2, ensure_ascii=False).encode("utf-8"))
        self.assertEqual(res2["source_format"], "v2")
        self.assertEqual(res2["card"]["name"], "测试角色 · 雾港")
        self.assertEqual(len(res2["card"]["character_book"]["entries"]), 1)

        v3 = cardlib.build_export_card(sample_card(), "v3")
        res3 = cardlib.import_card_bytes("v3.json", json.dumps(v3, ensure_ascii=False).encode("utf-8"))
        self.assertEqual(res3["source_format"], "v3")
        self.assertEqual(res3["card"]["system_prompt"], "保持角色。")

    def test_import_rejects_non_object_and_malformed(self):
        with self.assertRaises(ValueError):
            cardlib.import_card_bytes("bad.json", b"[1,2,3]")
        with self.assertRaises(ValueError):
            cardlib.import_card_bytes("bad.json", b"{not json")
        with self.assertRaises(ValueError):
            cardlib.import_card_bytes("empty.json", b"")

    def test_blank_card_analysis_blocks_export(self):
        report = cardlib.analyze_card(cardlib.blank_card())
        self.assertFalse(report["ok"])
        self.assertTrue(any("角色名称" in e for e in report["errors"]))

        good = cardlib.analyze_card(sample_card())
        self.assertTrue(good["ok"], good["errors"])


class PngTests(unittest.TestCase):
    def test_roundtrip_v2_png(self):
        card = sample_card()
        png, info = cardlib.render_card_png(card, "v2")
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(info["spec"], "chara_card_v2")
        extracted = cardlib.extract_card_from_png(png)
        self.assertEqual(extracted["source_format"], "v2")
        self.assertEqual(extracted["card"]["name"], "测试角色 · 雾港")
        self.assertEqual(extracted["card"]["first_mes"], "「你迟到了。」")
        self.assertTrue(any(k in extracted["chunks"] for k in ("chara", "ccv3")))

    def test_roundtrip_v3_png(self):
        card = sample_card()
        png, info = cardlib.render_card_png(card, "v3")
        self.assertEqual(info["spec"], "chara_card_v3")
        extracted = cardlib.extract_card_from_png(png)
        self.assertEqual(extracted["source_format"], "v3")
        self.assertEqual(extracted["card"]["creator_notes"], "备注")
        self.assertIn("ccv3", extracted["chunks"])

    def test_png_without_card_metadata(self):
        from PIL import Image
        import io
        buf = io.BytesIO()
        Image.new("RGB", (32, 32), (20, 20, 20)).save(buf, format="PNG")
        with self.assertRaises(ValueError):
            cardlib.extract_card_from_png(buf.getvalue())


if __name__ == "__main__":
    unittest.main(verbosity=2)
