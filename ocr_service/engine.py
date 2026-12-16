from __future__ import annotations

from dataclasses import dataclass, field
from threading import Lock
from typing import Any

import numpy as np
from PIL import Image
from rapidocr import RapidOCR


@dataclass(slots=True)
class OCRLineResult:
    """Single recognized text line from RapidOCR."""

    text: str
    confidence: float | None
    bbox: list[float]
    polygon: list[list[float]]


@dataclass(slots=True)
class OCREngineResult:
    """Structured output returned by RapidOCREngine."""

    text: str
    confidence: float | None
    bounding_boxes: list[list[float]] = field(default_factory=list)
    lines: list[OCRLineResult] = field(default_factory=list)
    status: str = "success"
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "confidence": self.confidence,
            "bounding_boxes": self.bounding_boxes,
            "lines": [
                {
                    "text": line.text,
                    "confidence": line.confidence,
                    "bbox": line.bbox,
                    "polygon": line.polygon,
                }
                for line in self.lines
            ],
            "status": self.status,
            "error": self.error,
        }


def _polygon_to_bbox(polygon: Any) -> list[float]:
    """Convert a 4-point OCR polygon into [x0, y0, x1, y1] coordinates."""
    coords = np.asarray(polygon, dtype=float)
    x_coords = coords[:, 0]
    y_coords = coords[:, 1]
    return [
        float(np.min(x_coords)),
        float(np.min(y_coords)),
        float(np.max(x_coords)),
        float(np.max(y_coords)),
    ]


class RapidOCREngine:
    """Singleton wrapper around RapidOCR for thread-safe engine reuse."""

    def __init__(self) -> None:
        self._engine: RapidOCR | None = None
        self._init_lock = Lock()

    def _get_engine(self) -> RapidOCR:
        if self._engine is None:
            with self._init_lock:
                if self._engine is None:
                    self._engine = RapidOCR()
        return self._engine

    def warmup(self) -> None:
        """Eagerly initialize the underlying RapidOCR engine."""
        self._get_engine()

    def recognize(self, image: Image.Image | np.ndarray) -> OCREngineResult:
        """Run RapidOCR on a decoded PIL Image or NumPy array."""
        if image is None:
            return OCREngineResult(
                text="",
                confidence=None,
                status="error",
                error="Input image is None.",
            )

        if isinstance(image, Image.Image):
            rgb_image = image.convert("RGB") if image.mode != "RGB" else image
            image_array = np.asarray(rgb_image)
        elif isinstance(image, np.ndarray):
            image_array = image
        else:
            return OCREngineResult(
                text="",
                confidence=None,
                status="error",
                error=f"Unsupported image input type: {type(image).__name__}",
            )

        if image_array.size == 0 or image_array.ndim < 2:
            return OCREngineResult(
                text="",
                confidence=None,
                status="error",
                error="Input image is empty.",
            )

        height, width = image_array.shape[:2]
        if height <= 0 or width <= 0:
            return OCREngineResult(
                text="",
                confidence=None,
                status="error",
                error="Input image has zero width or height.",
            )

        try:
            engine = self._get_engine()
            raw_result = engine(image_array)
        except Exception as exc:
            return OCREngineResult(
                text="",
                confidence=None,
                status="error",
                error=f"RapidOCR inference failed: {exc}",
            )

        txts = getattr(raw_result, "txts", None) or ()
        scores = getattr(raw_result, "scores", None)
        boxes = getattr(raw_result, "boxes", None)

        if not txts:
            return OCREngineResult(
                text="",
                confidence=None,
                bounding_boxes=[],
                lines=[],
                status="success",
                error=None,
            )

        lines: list[OCRLineResult] = []
        bounding_boxes: list[list[float]] = []
        valid_scores: list[float] = []
        text_parts: list[str] = []

        for idx, raw_text in enumerate(txts):
            text_str = str(raw_text).strip()
            if not text_str:
                continue

            score_val: float | None = None
            if scores is not None and idx < len(scores) and scores[idx] is not None:
                score_val = float(scores[idx])
                valid_scores.append(score_val)

            bbox: list[float] = []
            polygon: list[list[float]] = []
            if boxes is not None and idx < len(boxes) and boxes[idx] is not None:
                poly_arr = np.asarray(boxes[idx], dtype=float)
                polygon = [[float(pt[0]), float(pt[1])] for pt in poly_arr]
                bbox = _polygon_to_bbox(poly_arr)
                bounding_boxes.append(bbox)

            text_parts.append(text_str)
            lines.append(
                OCRLineResult(
                    text=text_str,
                    confidence=score_val,
                    bbox=bbox,
                    polygon=polygon,
                )
            )

        mean_confidence = (
            float(sum(valid_scores) / len(valid_scores)) if valid_scores else None
        )

        return OCREngineResult(
            text="\n".join(text_parts),
            confidence=mean_confidence,
            bounding_boxes=bounding_boxes,
            lines=lines,
            status="success",
            error=None,
        )


_default_engine = RapidOCREngine()


def get_ocr_engine() -> RapidOCREngine:
    """Return the shared RapidOCREngine singleton."""
    return _default_engine
