"""Phase 35 · 入库时从消息正文补文件名（纯离线）。"""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from common_func.media_naming import filename_from_chat, looks_like_filename  # noqa: E402


class TestLooksLikeFilename(unittest.TestCase):
    def test_accepts_real_file_names(self):
        for text in ("CCTV MODEL.pdf",
                     "75 inch Interactive Flat Panel (CVTE9679) catalogue .pdf",
                     "LED_Outdoor_Fixed_TW11_OD_Series_v2.6.pdf",
                     "报价单.xlsx"):
            self.assertTrue(looks_like_filename(text), text)

    def test_strips_n8n_document_prefix(self):
        self.assertTrue(looks_like_filename("[document] IEP Minutes 06.05.2025.pdf"))

    def test_rejects_sentences_and_urls(self):
        for text in ("", "好的，我看一下", "here is the price list",
                     "https://s3.example.com/x.pdf",
                     "第一行\n第二行.pdf",           # 多行不是文件名
                     "x" * 130 + ".pdf"):            # 超长
            self.assertFalse(looks_like_filename(text), text)


class TestFilenameFromChat(unittest.TestCase):
    def test_takes_second_line(self):
        chat = ("https://s3.eu-central-1.amazonaws.com/ultramsgmedia/2026/11/195048/b9c72ba5\n"
                "Smart WhiteBoard Omni-T3&T3C_55 to 98_V3.5.pdf")
        self.assertEqual(
            filename_from_chat(chat),
            "Smart WhiteBoard Omni-T3&T3C_55 to 98_V3.5.pdf")

    def test_inbound_document_caption(self):
        chat = "https://s3.eu-central-1.amazonaws.com/ultramsgmedia/2026/11/180338/2399c8\nCCTV MODEL.pdf"
        self.assertEqual(filename_from_chat(chat), "CCTV MODEL.pdf")

    def test_no_caption_returns_empty(self):
        self.assertEqual(
            filename_from_chat("https://s3.eu-central-1.amazonaws.com/ultramsgmedia/a/b"),
            "")

    def test_plain_text_caption_is_not_a_name(self):
        chat = "https://s3.eu-central-1.amazonaws.com/ultramsgmedia/a/b\n这就是您要的资料，请看下"
        self.assertEqual(filename_from_chat(chat), "")

    def test_document_prefix_removed(self):
        self.assertEqual(
            filename_from_chat("https://s3.eu-central-1.amazonaws.com/x\n[document] IEP Minutes.pdf"),
            "IEP Minutes.pdf")


if __name__ == "__main__":
    unittest.main()
