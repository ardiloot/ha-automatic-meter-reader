"""Open, encode, and optionally correct wide-angle lens distortion."""

from functools import cache
import io
import json
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
from PIL import Image, ImageOps

type Picture = npt.NDArray[np.uint8]
type Box = tuple[int, int, int, int]  # x, y, width, height


@cache
def lens_params() -> dict[str, Any]:
    """Return the calibration parameters of the 120° wide-angle lens."""
    data: dict[str, Any] = json.loads(
        Path(__file__).with_name("wide_angle.json").read_text("utf-8")
    )
    return data


def decode(data: bytes) -> Picture:
    """Return a picture from the camera as RGB."""
    if data[:2] == b"\xff\xd8" and data.count(b"\xff\xda") == 1:
        # A photo that lost data on the way is torn, and can show wrong digits. Pillow
        # only notices it without the end marker, and reads a few bytes ahead.
        data = data[: data.rfind(b"\xff\xd9")] + b"\xff\0" * 8
    try:
        with Image.open(io.BytesIO(data)) as image:
            # Browsers also turn a photo that was stored sideways
            return np.asarray(ImageOps.exif_transpose(image).convert("RGB"))
    except OSError as err:
        raise ValueError("The camera did not send a complete picture") from err


def encode(picture: Picture, quality: int = 85) -> bytes:
    """Return a picture as JPEG."""
    buffer = io.BytesIO()
    Image.fromarray(picture).save(buffer, "JPEG", quality=quality)
    return buffer.getvalue()


def bend(
    points: npt.NDArray[np.float64], width: int, height: int
) -> npt.NDArray[np.float64]:
    """Map straightened coordinates back onto a wide-angle photo."""
    lens = lens_params()
    camera = np.array(lens["camera_matrix"], dtype=np.float64)
    target = np.array(lens["new_camera_matrix"], dtype=np.float64)
    k1, k2, p1, p2, k3 = lens["distortion"]
    scale = np.array([width / 800, height / 600])
    x, y = np.moveaxis(
        (points / scale - 0.5 - target[:2, 2]) / target.diagonal()[:2], -1, 0
    )
    r2 = x * x + y * y
    radial = 1 + r2 * (k1 + r2 * (k2 + r2 * k3))
    bent = np.stack(
        [
            x * radial + 2 * p1 * x * y + p2 * (r2 + 2 * x * x),
            y * radial + p1 * (r2 + 2 * y * y) + 2 * p2 * x * y,
        ],
        axis=-1,
    )
    photo: npt.NDArray[np.float64] = (
        bent * camera.diagonal()[:2] + camera[:2, 2] + 0.5
    ) * scale
    return photo


@cache
def _lens_mesh(width: int, height: int) -> list[tuple[Box, tuple[float, ...]]]:
    """Return source quads for each mesh tile of the undistorted picture."""
    columns = np.arange(0, width + 1, width // 32)
    rows = np.arange(0, height + 1, height // 24)
    source = bend(
        np.stack(np.meshgrid(columns, rows), axis=-1).astype(np.float64), width, height
    )
    return [
        (
            (int(columns[j]), int(rows[i]), int(columns[j + 1]), int(rows[i + 1])),
            tuple(
                float(value)
                for corner in ((i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1))
                for value in source[corner]
            ),
        )
        for i in range(len(rows) - 1)
        for j in range(len(columns) - 1)
    ]


def straighten(picture: Picture, wide_angle: bool) -> Picture:
    """Undo barrel distortion when wide-angle lens correction is enabled."""
    if not wide_angle:
        return picture
    image = Image.fromarray(picture)
    return np.asarray(
        image.transform(
            image.size,
            Image.Transform.MESH,
            _lens_mesh(*image.size),
            Image.Resampling.BILINEAR,
        )
    )
