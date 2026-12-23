"""Words from pictures of documents: scans, phone photos of a letter, PDF pages with no text layer.

The OCR model runs on this computer, so a scan is read without an AI provider and nothing is sent anywhere. It also
means the AI never vouches for its own reading: its quotes are checked against the text found here.
"""
import io
import os
import threading

import numpy as np
import pillow_heif
from PIL import Image, ImageOps

pillow_heif.register_heif_opener()  # iPhone photos

SUFFIXES = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".tif", ".tiff", ".bmp"}
MAX_SIDE = 3000   # pixels: larger pictures only take longer
_LOCK = threading.Lock()
_ENGINE = None


def as_jpeg(path: str) -> bytes:
    """A picture as JPEG, for browsers and AI models that cannot open iPhone (HEIC) and other formats."""
    out = io.BytesIO()
    with Image.open(path) as im:
        ImageOps.exif_transpose(im).convert("RGB").save(out, "JPEG", quality=90)
    return out.getvalue()


def rows(cells: list[tuple[float, float, float, float, str]]) -> list[str]:
    """Pieces of text at (x0, y0, x1, y1) put back into rows, as a person reads them. Columns are kept 3 spaces apart."""
    out: list[list] = []
    for c in sorted(cells, key=lambda c: (c[1] + c[3]) / 2):
        middle, height = (c[1] + c[3]) / 2, c[3] - c[1]
        if out and abs(middle - out[-1][0]) < 0.5 * max(height, out[-1][1]):
            out[-1][2].append(c)
        else:
            out.append([middle, height, [c]])
    lines = []
    for _, height, row in out:
        row.sort(key=lambda c: c[0])
        line = row[0][4]
        for a, b in zip(row, row[1:]):
            line += ("   " if b[0] - a[2] > 0.8 * height else " ") + b[4]
        lines.append(line.strip())
    return lines


def _straighten(im: Image.Image) -> Image.Image:
    """Take out the few degrees of tilt a scanner or a hand leaves. Rows are sharpest in the row sums when they are level."""
    small = ImageOps.autocontrast(ImageOps.invert(im.convert("L")))
    small.thumbnail((900, 900))

    def sharpness(angle: float) -> float:
        sums = np.asarray(small.rotate(angle, resample=Image.Resampling.BILINEAR), dtype=float).sum(axis=1)
        return float(np.square(np.diff(sums)).sum())
    level = sharpness(0)
    best = max(np.arange(-6, 6.1, 0.5), key=sharpness)
    best = max(np.arange(best - 0.4, best + 0.41, 0.1), key=sharpness)
    if abs(best) < 0.15 or sharpness(best) < 1.05 * level:
        return im
    return im.rotate(float(best), resample=Image.Resampling.BICUBIC, expand=True, fillcolor="white")


def _trim(im: Image.Image) -> Image.Image:
    """Cut off empty margins. A line or two on a big blank page is otherwise too small for the model to notice."""
    ink = ImageOps.autocontrast(ImageOps.invert(im.convert("L"))).point(lambda v: 255 if v > 110 else 0)
    box = ink.getbbox()
    if box is None:
        return im
    pad = 40
    return im.crop((max(box[0] - pad, 0), max(box[1] - pad, 0), min(box[2] + pad, im.width), min(box[3] + pad, im.height)))


def _run(im: Image.Image) -> tuple[list[tuple], float]:
    """Text boxes, and how sure the model is of the words (0 when nothing was found)."""
    global _ENGINE
    with _LOCK:
        if _ENGINE is None:
            from rapidocr import RapidOCR

            _ENGINE = RapidOCR(params={"Global.log_level": "critical",
                                       "EngineConfig.onnxruntime.intra_op_num_threads": min(4, os.cpu_count() or 1)})
        # Without its own line turning, upside-down text scores badly, which is how the right way up is found.
        found = _ENGINE(np.asarray(im)[:, :, ::-1], use_cls=False)
    if not found.txts:
        return [], 0.0
    cells = [(min(p[0] for p in b), min(p[1] for p in b), max(p[0] for p in b), max(p[1] for p in b), words)
             for b, words in zip(found.boxes, found.txts)]
    return [tuple(map(float, c[:4])) + (c[4],) for c in cells], sum(found.scores) / len(found.scores)


def _sideways(cells: list[tuple]) -> bool:
    long = [c for c in cells if len(c[4]) > 3] or cells
    return sum(c[3] - c[1] > c[2] - c[0] for c in long) > len(long) / 2


def read_image(im: Image.Image) -> list[str]:
    """The rows of text in a picture, whichever way up the page is."""
    im = ImageOps.exif_transpose(im).convert("RGB")
    im.thumbnail((MAX_SIDE, MAX_SIDE))
    im = _straighten(im)
    cells, score = _run(im)
    if not cells:  # whole pages read best as they are, but a lone line is only seen up close
        im = _trim(im)
        cells, score = _run(im)
    if cells and (_sideways(cells) or score < 0.93):
        turned = [_run(im.rotate(a, expand=True)) for a in ((90, 270) if _sideways(cells) else (180,))]
        cells, _ = max([(cells, score), *turned], key=lambda r: r[1] * (not _sideways(r[0]) if r[0] else 0))
    return rows(cells)
