# -*- coding: utf-8 -*-
"""Image resolution tests (tool context + command message hash fallback)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from provenance import image_source  # noqa: E402
from tests.helpers import (  # noqa: E402
    GIF_BYTES,
    JPEG_BYTES,
    PNG_BYTES,
    WEBP_BYTES,
    FakeContext,
    image_message,
    image_capability_entry,
    make_plugin_context_result,
)


class ImageSourceTests(unittest.IsolatedAsyncioTestCase):
    def test_extract_hashes_and_reply_targets(self):
        message = {
            "raw_message": [
                {"type": "text", "data": "/AI吗"},
                {"type": "image", "hash": "h1"},
                {"type": "reply", "data": {"target_message_id": "qm1"}},
                {"type": "reply", "data": "qm2"},
                {"type": "image", "hash": "h2"},
                {"type": "image", "hash": ""},
            ]
        }
        self.assertEqual(image_source.image_hashes(message), ["h1", "h2"])
        self.assertEqual(image_source.reply_target_ids(message), ["qm1", "qm2"])
        self.assertEqual(image_source.image_hashes(None), [])
        self.assertEqual(image_source.reply_target_ids("bad"), [])

    async def test_tool_resolves_context_image(self):
        ctx = FakeContext(maisaka_results=[make_plugin_context_result(PNG_BYTES, "hpng")])
        image = await image_source.resolve_tool_image(ctx, "s1", "m1", 0)
        self.assertEqual(image.data, PNG_BYTES)
        self.assertEqual(image.mime, "image/png")
        self.assertEqual(image.filename, "image.png")
        self.assertEqual(image.image_hash, "hpng")
        self.assertEqual(ctx.maisaka.context.calls, [("s1", "m1", 0)])

    async def test_tool_falls_back_to_image_hash(self):
        ctx = FakeContext(
            maisaka_results=[{"success": False, "error": "没有找到消息"}],
            messages={"m1": image_message("m1", ["h1", "h2"])},
            images_by_hash={"h2": image_capability_entry(GIF_BYTES, "h2")},
        )
        image = await image_source.resolve_tool_image(ctx, "s1", "m1", 1)
        self.assertEqual(image.data, GIF_BYTES)
        self.assertEqual(image.image_index, 1)
        self.assertEqual(ctx.capability_calls[0], ("image.get_by_hash", {"hash": "h2"}))
        self.assertFalse(ctx.message.calls[0]["include_binary_data"])

    async def test_tool_errors_for_missing_and_out_of_range(self):
        ctx = FakeContext(maisaka_results=[{"success": False, "error": "没有找到消息"}])
        with self.assertRaises(image_source.ImageSourceError):
            await image_source.resolve_tool_image(ctx, "s1", "m1", 0)
        ctx = FakeContext(messages={"m1": image_message("m1", ["h1"])})
        with self.assertRaises(image_source.ImageSourceError) as cm:
            await image_source.resolve_tool_image(ctx, "s1", "m1", 2)
        self.assertIn("超出范围", str(cm.exception))
        with self.assertRaises(image_source.ImageSourceError):
            await image_source.resolve_tool_image(ctx, "s1", "", 0)
        with self.assertRaises(image_source.ImageSourceError):
            await image_source.resolve_tool_image(ctx, "s1", "m1", -1)

    async def test_tool_no_images_message(self):
        ctx = FakeContext(messages={"m1": image_message("m1", [])})
        with self.assertRaises(image_source.ImageSourceError) as cm:
            await image_source.resolve_tool_image(ctx, "s1", "m1", 0)
        self.assertIn("没有可检查的图片", str(cm.exception))

    async def test_command_current_image(self):
        ctx = FakeContext(images_by_hash={"h1": image_capability_entry(JPEG_BYTES, "h1")})
        message = image_message("m1", ["h1"], text="/AI吗")
        images = await image_source.resolve_command_images(ctx, message, "s1", 1)
        self.assertEqual(len(images), 1)
        self.assertEqual(images[0].data, JPEG_BYTES)
        self.assertEqual(images[0].mime, "image/jpeg")
        self.assertEqual(ctx.maisaka.context.calls, [])

    async def test_command_limit_and_order(self):
        ctx = FakeContext(
            images_by_hash={
                "h1": image_capability_entry(PNG_BYTES, "h1"),
                "h2": image_capability_entry(WEBP_BYTES, "h2"),
                "h3": image_capability_entry(GIF_BYTES, "h3"),
            }
        )
        message = image_message("m1", ["h1", "h2", "h3"])
        images = await image_source.resolve_command_images(ctx, message, "s1", 2)
        self.assertEqual([img.mime for img in images], ["image/png", "image/webp"])

    async def test_command_quoted_image(self):
        ctx = FakeContext(
            messages={"qm1": image_message("qm1", ["hq"])},
            images_by_hash={"hq": image_capability_entry(GIF_BYTES, "hq")},
        )
        message = image_message("m1", [], text="/AI吗", reply_to="qm1")
        images = await image_source.resolve_command_images(ctx, message, "s1", 1)
        self.assertEqual(images[0].data, GIF_BYTES)
        self.assertEqual(ctx.message.calls[0]["message_id"], "qm1")
        self.assertFalse(ctx.message.calls[0]["include_binary_data"])

    async def test_command_no_image_guidance(self):
        ctx = FakeContext()
        message = image_message("m1", [], text="/AI吗")
        with self.assertRaises(image_source.ImageSourceError) as cm:
            await image_source.resolve_command_images(ctx, message, "s1", 1)
        self.assertIn("没有找到可检查的图片", str(cm.exception))

    async def test_bad_image_payload_is_reported(self):
        ctx = FakeContext(images_by_hash={"h1": {"base64": "not-base64", "hash": "h1"}})
        message = image_message("m1", ["h1"])
        with self.assertRaises(image_source.ImageSourceError):
            await image_source.resolve_command_images(ctx, message, "s1", 1)
        ctx = FakeContext(images_by_hash={"h1": {"base64": "", "hash": "h1"}})
        with self.assertRaises(image_source.ImageSourceError):
            await image_source.resolve_command_images(ctx, image_message("m1", ["h1"]), "s1", 1)


if __name__ == "__main__":
    unittest.main()
