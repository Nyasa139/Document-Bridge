"""Render and recognize scanned PDF pages using local OCR models."""
from contextlib import closing
from math import sqrt
import os
from pathlib import Path
from unicodedata import normalize


LANGUAGE_CODES = ("hin", "kan", "tam", "tel", "mal", "eng")
TESSDATA_DIR = Path(__file__).resolve().parent / "models" / "tessdata"
OCR_DPI = 300
PAGE_OCR_TIMEOUT_MS = 45_000
MAX_RENDER_PIXELS = 12_000_000


class OcrUnavailable(Exception):
    """The local OCR runtime or model files are missing."""


class OcrPageError(Exception):
    """The renderer or OCR engine could not process this page."""


class ScannedPdf:
    def __init__(self, file, language=None):
        try:
            import pypdfium2 as pdfium
            from tesserocr import OEM, PSM, PyTessBaseAPI
        except (ImportError, OSError) as exc:
            raise OcrUnavailable("Install the local OCR packages before uploading scanned PDFs.") from exc

        tessdata = Path(os.getenv("OCR_TESSDATA_DIR") or TESSDATA_DIR).resolve()
        languages = (language,) if language else LANGUAGE_CODES
        if any(not (tessdata / f"{code}.traineddata").is_file() for code in languages):
            raise OcrUnavailable("Install the offline OCR language files before uploading scanned PDFs.")
        try:
            self.engine = PyTessBaseAPI(
                path=str(tessdata), lang="+".join(languages),
                oem=OEM.LSTM_ONLY, psm=PSM.AUTO,
            )
        except (RuntimeError, OSError) as exc:
            raise OcrUnavailable("Could not start the offline OCR engine. Check its language files.") from exc

        try:
            file.seek(0)
            self.document = pdfium.PdfDocument(file.read())
        except (pdfium.PdfiumError, ValueError, OSError) as exc:
            self.engine.End()
            raise OcrPageError("Could not open the PDF for OCR.") from exc
        self.render_error = pdfium.PdfiumError

    def close(self):
        try:
            self.document.close()
        finally:
            self.engine.End()

    def text(self, page_index):
        try:
            with closing(self.document[page_index]) as page:
                width, height = page.get_size()
                scale = min(OCR_DPI / 72, sqrt(MAX_RENDER_PIXELS / (width * height)))
                with closing(page.render(scale=scale)) as bitmap:
                    with bitmap.to_pil().convert("L") as image:
                        self.engine.SetImage(image)
                        if not self.engine.Recognize(timeout=PAGE_OCR_TIMEOUT_MS):
                            raise OcrPageError("OCR did not finish on this page. Try a clearer or lower-resolution scan.")
                        text = self.engine.GetUTF8Text()
            return normalize("NFC", text).strip()
        except (self.render_error, ValueError, ZeroDivisionError, RuntimeError, OSError) as exc:
            raise OcrPageError("Could not read this scanned page.") from exc
