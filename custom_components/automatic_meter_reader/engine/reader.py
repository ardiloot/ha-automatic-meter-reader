"""Read a calibrated meter and generate its diagnostic picture."""

import base64
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any, Self

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .align import MIN_MATCH, Aligner
from .geometry import (
    Corners,
    Crop,
    Layout,
    Matrix,
    homography,
    rectified_layout,
    rotate_clockwise,
    to_corners,
    warp,
)
from .picture import Picture, decode, encode, straighten
from .recognizer import NOT_A_DIGIT, READABLE, STILL, SURE, Floats, get_recognizer

type Color = tuple[int, int, int]

GREEN, RED, YELLOW = (0, 220, 80), (255, 80, 60), (255, 193, 7)


@dataclass(frozen=True, slots=True, kw_only=True)
class Calibration:
    """Private per-meter calibration: full reference photo, framing, and register."""

    picture: bytes  # Full original reference JPEG from the camera
    wide_angle: bool
    rot90: int
    fine_deg: float
    crop: Crop
    corners: Corners
    digits: int
    decimals: int

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Load a stored calibration."""
        raw_crop = data["crop"]
        crop: Crop = (
            float(raw_crop[0]),
            float(raw_crop[1]),
            float(raw_crop[2]),
            float(raw_crop[3]),
        )
        return cls(
            picture=base64.b64decode(data["picture"]),
            wide_angle=bool(data["wide_angle"]),
            rot90=int(data["rot90"]),
            fine_deg=float(data["fine_deg"]),
            crop=crop,
            corners=to_corners(data["corners"]),
            digits=int(data["digits"]),
            decimals=int(data["decimals"]),
        )

    def as_dict(self) -> dict[str, Any]:
        """Serialize the calibration for Home Assistant storage."""
        return {
            **asdict(self),
            "crop": list(self.crop),
            "corners": [list(pt) for pt in self.corners],
            "picture": base64.b64encode(self.picture).decode(),
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class Reading:
    """Result of reading one picture."""

    digits: str  # 'x' when a wheel is between digits
    text: str  # formatted reading with decimal point
    value: float | None
    confidences: list[float]
    confidence: float
    alignment: float
    picture: bytes


def _recognize(
    rectified: Picture,
    boxes: Floats,
    decimals: int,
    readable: float,
    alignment: float,
    fallback: Picture | None = None,
) -> Reading:
    """Run digit recognition on a rectified register and build the diagnostic image."""
    rec = get_recognizer()
    shown = rec.read_steady(rectified, boxes)
    still = float(rec.read_still(rectified, boxes[-1])[shown[-1].argmax()])
    likely = shown[:, :NOT_A_DIGIT].max(axis=1)
    confidences = [round(float(value), 3) for value in likely]
    digits = "".join("0123456789x"[digit] for digit in shown.argmax(axis=1))
    colors = [GREEN if sure >= readable else RED for sure in confidences]
    if confidences[-1] < SURE or still < STILL:
        digits = digits[:-1] + "x"
        colors[-1] = YELLOW  # Normal while the last wheel is turning
    lowest = digits[:-1] + digits[-1].replace("x", "0")
    split = len(boxes) - decimals
    diagnostic = (
        fallback
        if fallback is not None
        else _annotate(rectified, boxes, digits, colors)
    )
    return Reading(
        digits=digits,
        text=f"{digits[:split].lstrip('0') or '0'}.{digits[split:]}".rstrip("."),
        value=(None if "x" in lowest else int(lowest) / 10**decimals),
        confidences=confidences,
        confidence=min(confidences[:-1]) if len(confidences) > 1 else confidences[0],
        alignment=round(alignment, 3),
        picture=encode(diagnostic),
    )


def read_register(
    flat: Picture,
    corners: Corners,
    digits: int,
    decimals: int,
    readable: float = READABLE,
) -> Reading:
    """Rectify and recognize a register directly on a lens-corrected picture."""
    layout = rectified_layout(corners, digits)
    rectified = warp(flat, homography(layout.dst_quad, corners), layout.size)
    return _recognize(rectified, layout.boxes, decimals, readable, alignment=1.0)


class Reader:
    """Stabilize and read routine camera snapshots using a meter's calibration."""

    def __init__(self, calibration: Calibration, readable: float = READABLE) -> None:
        """Prepare the reader for routine pictures of one meter."""
        self._calibration = calibration
        self._readable = readable
        self._layout: Layout | None = None
        self._ref_matrix: Matrix | None = None
        self._aligner: Aligner | None = None

    def _prepare(self) -> tuple[Layout, Matrix, Aligner]:
        if self._aligner is None:
            cal = self._calibration
            ref_flat = straighten(decode(cal.picture), cal.wide_angle)
            layout = rectified_layout(cal.corners, cal.digits)
            ref_matrix = homography(layout.dst_quad, cal.corners)
            ref_view = warp(ref_flat, ref_matrix, layout.size)
            ref_mask = warp(np.full_like(ref_flat, 255), ref_matrix, layout.size)
            self._layout = layout
            self._ref_matrix = ref_matrix
            self._aligner = Aligner(ref_view, ref_mask, layout.boxes)
        assert self._layout is not None and self._ref_matrix is not None
        return self._layout, self._ref_matrix, self._aligner

    def read(self, data: bytes) -> Reading:
        """Capture-to-reading pipeline: lens correct, stabilize, single-warp, read."""
        cal = self._calibration
        flat = straighten(decode(data), cal.wide_angle)
        layout, ref_matrix, aligner = self._prepare()

        # Search window 1.5x larger around the calibrated register for camera movement
        search_w, search_h = round(1.5 * layout.width), round(1.5 * layout.height)
        dx, dy = (search_w - layout.width) / 2.0, (search_h - layout.height) / 2.0
        to_ref = np.array([[1.0, 0.0, -dx], [0.0, 1.0, -dy], [0.0, 0.0, 1.0]])
        search_matrix: Matrix = ref_matrix @ to_ref
        search = warp(flat, search_matrix, (search_w, search_h))

        move_matrix, alignment = aligner.align(search)
        # Single warp directly from the lens-corrected photo (no double resampling)
        rectified = warp(flat, search_matrix @ move_matrix, layout.size)
        fallback = (
            _outline_fallback(flat, cal.corners, cal.rot90)
            if alignment < MIN_MATCH
            else None
        )
        return _recognize(
            rectified,
            layout.boxes,
            cal.decimals,
            self._readable,
            alignment,
            fallback=fallback,
        )


def _outline_fallback(flat: Picture, corners: Corners, rot90: int) -> Picture:
    """Show the full picture with the last register outline when alignment fails."""
    image = Image.fromarray(np.ascontiguousarray(flat))
    draw = ImageDraw.Draw(image)
    pts = [tuple(pt) for pt in corners] + [tuple(corners[0])]
    draw.line(pts, fill="black", width=6)
    draw.line(pts, fill=RED, width=3)
    return rotate_clockwise(np.asarray(image), rot90)


def _annotate(
    picture: Picture, boxes: Floats, digits: str, colors: list[Color]
) -> Picture:
    """Draw clear digit boxes and recognized digits on the rectified register."""
    image = Image.fromarray(np.ascontiguousarray(picture))
    draw = ImageDraw.Draw(image)
    for (x, y, width, height), digit, color in zip(
        boxes.tolist(), digits, colors, strict=True
    ):
        right, bottom = x + width, y + height
        draw.rectangle((x - 2, y - 2, right + 2, bottom + 2), outline="black", width=2)
        draw.rectangle((x, y, right, bottom), outline=color, width=2)
        draw.text(
            (x + width / 2, y - 4),
            digit,
            fill=color,
            font=ImageFont.load_default(height * 0.6),
            anchor="mb",
            stroke_width=2,
            stroke_fill=(0, 0, 0),
        )
    return np.asarray(image)
