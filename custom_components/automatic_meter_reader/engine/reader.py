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
    Matrix,
    homography,
    rectified_layout,
    rotate_clockwise,
    to_corners,
    transform_points,
    warp,
)
from .picture import Picture, decode, encode, straighten
from .recognizer import STILL, SURE, Floats, get_recognizer

type Color = tuple[int, int, int]

GREEN, RED, YELLOW = (0, 220, 80), (255, 80, 60), (255, 193, 7)
BLUE = (3, 169, 244)  # Where the digits were during setup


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
        values: dict[str, Any] = {
            **data,
            "crop": tuple(data["crop"]),
            "corners": to_corners(data["corners"]),
            "picture": base64.b64decode(data["picture"]),
        }
        return cls(**values)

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
    wheel: Picture  # The last one, small and gray


def _recognize(
    rectified: Picture,
    boxes: Floats,
    decimals: int,
    readable: float,
    alignment: float,
    before: Corners | None = None,
    fallback: Picture | None = None,
    stamp: str = "",
) -> Reading:
    """Run digit recognition on a rectified register and build the diagnostic image."""
    rec = get_recognizer()
    found, certain = rec.read_steady(rectified, boxes)
    still = float(rec.read_still(rectified, boxes[-1])[found[-1]])
    confidences = [round(float(value), 3) for value in certain]
    digits = "".join("0123456789x"[digit] for digit in found)
    colors = [GREEN if sure >= readable else RED for sure in confidences]
    if confidences[-1] < SURE or still < STILL:
        digits = digits[:-1] + "x"
        colors[-1] = YELLOW  # Normal while the last wheel is turning
    lowest = digits[:-1] + digits[-1].replace("x", "0")
    split = len(boxes) - decimals
    diagnostic = (
        fallback
        if fallback is not None
        else _annotate(rectified, boxes, digits, colors, before)
    )
    return Reading(
        digits=digits,
        text=f"{digits[:split].lstrip('0') or '0'}.{digits[split:]}".rstrip("."),
        value=(None if "x" in lowest else int(lowest) / 10**decimals),
        confidences=confidences,
        confidence=min(confidences[:-1]) if len(confidences) > 1 else confidences[0],
        alignment=round(alignment, 3),
        picture=encode(_stamp(diagnostic, stamp)),
        wheel=_last_wheel(rectified, boxes),
    )


def _last_wheel(rectified: Picture, boxes: Floats) -> Picture:
    """Return the last wheel, with a part of the digits above and below."""
    x, y, width, height = boxes[-1].tolist()
    around = x, y - height / 4, x + width, y + height * 5 / 4
    image = Image.fromarray(rectified).convert("L")
    return np.asarray(image.resize((16, 60), Image.Resampling.BOX, around))


def read_register(
    flat: Picture, corners: Corners, digits: int, decimals: int
) -> Reading:
    """Rectify and recognize a register directly on a lens-corrected picture."""
    layout = rectified_layout(corners, digits)
    rectified = warp(flat, homography(layout.dst_quad, corners), layout.size)
    return _recognize(rectified, layout.boxes, decimals, SURE, alignment=1.0)


class Reader:
    """Stabilize and read routine camera snapshots using a meter's calibration."""

    def __init__(self, calibration: Calibration, readable: float = SURE) -> None:
        """Prepare the reader for routine pictures of one meter."""
        self._calibration = calibration
        self._readable = readable
        self._layout = rectified_layout(calibration.corners, calibration.digits)
        self._aligner: Aligner | None = None

    def _align(self, flat: Picture) -> tuple[Matrix, float]:
        cal = self._calibration
        if self._aligner is None:
            reference = straighten(decode(cal.picture), cal.wide_angle)
            self._aligner = Aligner(reference, cal.corners, self._layout)
        return self._aligner.align(flat)

    def find(self, flat: Picture) -> Corners | None:
        """Return where the digits are now, or None if the camera moved too far."""
        matrix, alignment = self._align(flat)
        if alignment < MIN_MATCH:
            return None
        return to_corners(transform_points(matrix, self._layout.dst_quad))

    def read(self, data: bytes, stamp: str = "") -> Reading:
        """Capture-to-reading pipeline: lens correct, stabilize, single-warp, read."""
        cal = self._calibration
        flat = straighten(decode(data), cal.wide_angle)
        matrix, alignment = self._align(flat)
        fallback = (
            _outline_fallback(flat, cal.corners, cal.rot90)
            if alignment < MIN_MATCH
            else None
        )
        return _recognize(
            warp(flat, matrix, self._layout.size),
            self._layout.boxes,
            cal.decimals,
            self._readable,
            alignment,
            before=to_corners(transform_points(np.linalg.inv(matrix), cal.corners)),
            fallback=fallback,
            stamp=stamp,
        )


def _stamp(picture: Picture, text: str) -> Picture:
    """Write when the photo was taken in the lower left corner."""
    image = Image.fromarray(np.ascontiguousarray(picture))
    size = image.width / 32
    ImageDraw.Draw(image).text(
        (size / 2, image.height - size / 2),
        text,
        fill="white",
        font=ImageFont.load_default(size),
        anchor="lb",
        stroke_width=size / 16,
        stroke_fill="black",
    )
    return np.asarray(image)


def _outline_fallback(flat: Picture, corners: Corners, rot90: int) -> Picture:
    """Show the full picture with the register during setup when alignment fails."""
    image = Image.fromarray(np.ascontiguousarray(flat))
    ImageDraw.Draw(image).polygon(corners, outline=BLUE, width=max(image.size) // 150)
    return rotate_clockwise(np.asarray(image), rot90)


def _annotate(
    picture: Picture,
    boxes: Floats,
    digits: str,
    colors: list[Color],
    before: Corners | None,
) -> Picture:
    """Draw clear digit boxes and recognized digits on the rectified register."""
    image = Image.fromarray(np.ascontiguousarray(picture))
    draw = ImageDraw.Draw(image)
    if before:
        draw.polygon(before, outline=BLUE, width=2)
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
