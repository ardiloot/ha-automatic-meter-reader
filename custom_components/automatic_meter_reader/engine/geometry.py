"""2D projective geometry for meter registers and soft-crop framing."""

from dataclasses import dataclass
import math

import numpy as np
import numpy.typing as npt
from PIL import Image

from .picture import Picture
from .recognizer import HEIGHT as DIGIT_H, WIDTH as DIGIT_W, Floats

type Matrix = npt.NDArray[np.float64]
type Point = tuple[float, float]
type Corners = tuple[Point, Point, Point, Point]  # TL, TR, BR, BL
type Crop = tuple[float, float, float, float]  # x, y, w, h in 0..1

# Canonical height of the rectified register in pixels
REGISTER_HEIGHT = 64.0


@dataclass(frozen=True, slots=True)
class Layout:
    """Canonical rectified register frame with surrounding context."""

    width: int
    height: int
    pad_x: float
    pad_y: float
    reg_w: float
    reg_h: float
    digit_w: float
    pitch: float
    dst_quad: Matrix
    boxes: Floats

    @property
    def size(self) -> tuple[int, int]:
        """Return (width, height) of the rectified image."""
        return self.width, self.height


def rectified_layout(
    corners: Corners,
    digits: int,
    *,
    pad_x_factor: float = 2.0,
    pad_y_factor: float = 1.8,
) -> Layout:
    """Return the canonical horizontal register layout for a 4-corner quad."""
    pts = np.asarray(corners, dtype=np.float64)
    quad_w = max(
        16.0,
        float(np.linalg.norm(pts[1] - pts[0]) + np.linalg.norm(pts[2] - pts[3])) / 2.0,
    )
    quad_h = max(
        10.0,
        float(np.linalg.norm(pts[3] - pts[0]) + np.linalg.norm(pts[2] - pts[1])) / 2.0,
    )
    reg_h = REGISTER_HEIGHT
    reg_w = max(reg_h * 1.5, reg_h * (quad_w / quad_h))
    digit_w = reg_h * (DIGIT_W / DIGIT_H)
    pitch = (reg_w - digit_w) / max(digits - 1, 1)
    pad_x = max(digit_w * pad_x_factor, pitch * pad_x_factor)
    pad_y = reg_h * pad_y_factor
    width = max(64, round(reg_w + 2 * pad_x))
    height = max(64, round(reg_h + 2 * pad_y))
    dst_quad = np.array(
        [
            [pad_x, pad_y],
            [pad_x + reg_w, pad_y],
            [pad_x + reg_w, pad_y + reg_h],
            [pad_x, pad_y + reg_h],
        ],
        dtype=np.float64,
    )
    centers_x = np.linspace(pad_x + digit_w / 2, pad_x + reg_w - digit_w / 2, digits)
    boxes = np.stack(
        [
            centers_x - digit_w / 2,
            np.full(digits, pad_y),
            np.full(digits, digit_w),
            np.full(digits, reg_h),
        ],
        axis=-1,
    ).astype(np.float32)
    return Layout(
        width=width,
        height=height,
        pad_x=pad_x,
        pad_y=pad_y,
        reg_w=reg_w,
        reg_h=reg_h,
        digit_w=digit_w,
        pitch=pitch,
        dst_quad=dst_quad,
        boxes=boxes,
    )


def homography(dst: npt.ArrayLike, src: npt.ArrayLike) -> Matrix:
    """Return the 3x3 projective matrix mapping dst (x, y) -> src (x, y)."""
    dst_pts = np.asarray(dst, dtype=np.float64)
    src_pts = np.asarray(src, dtype=np.float64)
    rows: list[list[float]] = []
    rhs: list[float] = []
    for (xd, yd), (xs, ys) in zip(dst_pts.tolist(), src_pts.tolist(), strict=True):
        rows.append([xd, yd, 1.0, 0.0, 0.0, 0.0, -xs * xd, -xs * yd])
        rhs.append(xs)
        rows.append([0.0, 0.0, 0.0, xd, yd, 1.0, -ys * xd, -ys * yd])
        rhs.append(ys)
    try:
        coeffs = np.linalg.solve(
            np.array(rows, dtype=np.float64), np.array(rhs, dtype=np.float64)
        )
    except np.linalg.LinAlgError as err:
        raise ValueError("Invalid register corners") from err
    matrix: Matrix = np.append(coeffs, 1.0).reshape(3, 3)
    return matrix


def transform_points(matrix: Matrix, points: npt.ArrayLike) -> Matrix:
    """Apply a 3x3 projective matrix to an (N, 2) array of points."""
    pts = np.asarray(points, dtype=np.float64)
    hom = np.column_stack([pts, np.ones(len(pts), dtype=np.float64)])
    mapped = hom @ matrix.T
    result: Matrix = mapped[:, :2] / mapped[:, 2:3]
    return result


def to_corners(points: npt.ArrayLike) -> Corners:
    """Convert 4 (x, y) points into a typed Corners tuple."""
    pts = np.asarray(points, dtype=np.float64)
    return (
        (float(pts[0, 0]), float(pts[0, 1])),
        (float(pts[1, 0]), float(pts[1, 1])),
        (float(pts[2, 0]), float(pts[2, 1])),
        (float(pts[3, 0]), float(pts[3, 1])),
    )


def warp(picture: Picture, matrix: Matrix, size: tuple[int, int]) -> Picture:
    """Warp a picture with a 3x3 dst->src projective matrix."""
    coeffs = (matrix / matrix[2, 2]).ravel()[:8].tolist()
    image = Image.fromarray(np.ascontiguousarray(picture)).transform(
        size, Image.Transform.PERSPECTIVE, coeffs, Image.Resampling.BILINEAR
    )
    return np.asarray(image)


def frame_crop(
    picture: Picture, rot90: int, fine_deg: float, crop: Crop
) -> tuple[Picture, Matrix]:
    """Extract the Step 1 oriented soft-crop view and its crop->base matrix."""
    base_h, base_w = picture.shape[:2]
    frame_w, frame_h = (base_h, base_w) if rot90 % 180 else (base_w, base_h)
    x, y, w, h = crop
    cx0, cy0 = x * frame_w, y * frame_h
    rad = math.radians(rot90 + fine_deg)
    cos_r, sin_r = math.cos(rad), math.sin(rad)

    dx0, dy0 = cx0 - frame_w / 2.0, cy0 - frame_h / 2.0
    bx0 = base_w / 2.0 + dx0 * cos_r + dy0 * sin_r
    by0 = base_h / 2.0 - dx0 * sin_r + dy0 * cos_r

    crop_to_base = np.array(
        [[cos_r, sin_r, bx0], [-sin_r, cos_r, by0], [0.0, 0.0, 1.0]], dtype=np.float64
    )
    out_size = max(1, round(w * frame_w)), max(1, round(h * frame_h))
    return warp(picture, crop_to_base, out_size), crop_to_base


def rotate_clockwise(picture: Picture, rot90: int) -> Picture:
    """Rotate a picture clockwise by a multiple of 90 degrees."""
    turns = (rot90 % 360) // 90
    if not turns:
        return picture
    return np.ascontiguousarray(np.rot90(picture, -turns))
