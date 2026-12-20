import unittest
from extraction_policy import needs_ocr, broken_font_run


class PageRouting(unittest.TestCase):
    def test_native(self):
        for text in ["वर्षा जल संचयन", "తెలుగు", "தமிழ்", "ಕನ್ನಡ", "മലയാളം", "OK", "42"]:
            self.assertFalse(needs_ocr(text))
            self.assertFalse(broken_font_run(text, {"/BaseFont": "/XYZ+DevLys-010"}))

    def test_images(self):
        self.assertTrue(needs_ocr("", True))
        self.assertTrue(needs_ocr("Page 1", True))
        self.assertFalse(needs_ocr("Readable paragraph", True))
        self.assertFalse(needs_ocr(" "))

    def test_damaged(self):
        for text in ["���", "(cid:12)", "\ue001\ue002"]:
            self.assertTrue(needs_ocr(text))
        self.assertEqual(broken_font_run("lap;u", {"/BaseFont": "/ABC+Amar-Normal"}), "hin")
