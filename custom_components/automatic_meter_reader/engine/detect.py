"""Gentle snapping and optional on-demand detection within the prepared crop."""

from functools import reduce
import math

import numpy as np
import numpy.typing as npt

from .geometry import (
    Corners,
    Crop,
    Layout,
    Matrix,
    frame_crop,
    homography,
    rectified_layout,
    to_corners,
    transform_points,
    warp,
)
from .picture import Picture
from .recognizer import (
    HEIGHT,
    NOT_A_DIGIT,
    READABLE,
    STEP,
    STILL,
    WIDTH,
    Floats,
    Recognizer,
)

# A thin vertical bar or gap often looks like a 1, so weight 1 lower during search
PROOF = np.array([1, 0.4, 1, 1, 1, 1, 1, 1, 1, 1, 0], dtype=np.float32)
TINY = 1e-30
SIZES = 4
SLOPES = np.tan(np.radians(np.arange(-12, 13, 3)))
TAPERS = (0.0, -0.11, 0.11, -0.22, 0.22)


def _smooth(shown: Floats) -> Floats:
    padded = np.pad(shown, ((1, 1), *((0, 0),) * (shown.ndim - 1)))
    total: Floats = padded[:-2] + padded[1:-1] + padded[2:]
    return total / np.float32(3)


def _scan(recognizer: Recognizer, picture: Picture, finest: float) -> Floats:
    """Return digit-likeness maps across SIZES scales for one prepared orientation."""
    looks: list[Floats] = []
    for size in reversed(range(SIZES)):
        share = 2 ** ((size - SIZES + 1) / 2)
        shown = recognizer.scan(picture, finest * share)
        proof = _smooth(shown * PROOF).max(axis=-1)
        rows, cols = (
            np.rint(((np.arange(count) * STEP + half) * share - half) / STEP)
            .clip(0, limit - 1)
            .astype(int)
            for count, limit, half in zip(
                looks[0].shape if looks else proof.shape,
                proof.shape,
                (HEIGHT / 2, WIDTH / 2),
                strict=True,
            )
        )
        looks.append(proof[np.ix_(rows, cols)])
    return np.stack(looks[::-1])


def _nearby(looks: Floats) -> Floats:
    padded = np.pad(looks, ((0, 0), (2, 2), (1, 1)))
    h, w = looks.shape[1:]
    return reduce(
        np.maximum,
        (padded[:, dy : dy + h, dx : dx + w] for dy in range(5) for dx in range(3)),
    )


def _candidates(
    digits: int, finest: float, looks: Floats
) -> list[tuple[float, Matrix]]:
    """Return best candidate register quads for each taper inside one crop."""
    h, w = looks.shape[1:]
    digit, last, empty = (
        np.pad(look, ((0, 0), (w, w), (2 * w, 2 * w)))
        for look in (looks, looks / np.float32(2), -_nearby(looks))
    )
    parts: list[Floats] = [empty, *[digit] * (digits - 1), last, empty]
    half = (digits - 1) / 2
    wheels = np.arange(-1, digits + 1) - half
    found: list[tuple[float, Matrix]] = []
    for taper in TAPERS:
        best = (-math.inf, 0, 0, 0, 0.0, 0.0)
        far = 1 + taper / half * wheels
        for size in range(SIZES):
            look = np.rint(size + 3 * np.log2(far)).clip(0, SIZES - 1).astype(int)
            wide = WIDTH / STEP * 2 ** ((SIZES - 1 - size) / 2)
            for pitch in np.arange(wide, w / (digits - 1), wide / 5):
                along = wheels * pitch / far
                lefts = np.rint(along).astype(int) + 2 * w
                for slope in SLOPES:
                    tops = np.rint(along * slope).astype(int) + w
                    score = np.zeros((h, w), dtype=np.float32)
                    for part, k, top, left in zip(
                        parts, look, tops, lefts, strict=True
                    ):
                        score += part[k, top : top + h, left : left + w]
                    y, x = divmod(int(score.argmax()), w)
                    if score[y, x] > best[0]:
                        best = (float(score[y, x]), x, y, size, float(pitch), slope)
        good, x, y, size, pitch, slope = best
        ends = np.array([-half, half]) * pitch / (1 + taper * np.array([-1, 1]))
        x0, x1 = ((x + ends) * STEP + WIDTH / 2) / finest
        y0, y1 = ((y + ends * slope) * STEP + HEIGHT / 2) / finest
        tall = HEIGHT / finest * 2 ** ((SIZES - 1 - size) / 2)
        h0, h1 = tall / (1 - taper), tall / (1 + taper)
        found.append((good, _quad_from_ends((x0, y0), (x1, y1), (h0, h1))))
    return found


def _quad_from_ends(
    first: tuple[float, float],
    last: tuple[float, float],
    heights: tuple[float, float],
) -> Matrix:
    """Build [TL, TR, BR, BL] corners from first/last digit centers and heights."""
    dx, dy = last[0] - first[0], last[1] - first[1]
    span = max(math.hypot(dx, dy), 1.0)
    ux, uy = dx / span, dy / span
    vx, vy = -uy, ux
    h0, h1 = heights
    w0, w1 = h0 * WIDTH / HEIGHT / 2, h1 * WIDTH / HEIGHT / 2
    return np.array(
        [
            [first[0] - w0 * ux - h0 / 2 * vx, first[1] - w0 * uy - h0 / 2 * vy],
            [last[0] + w1 * ux - h1 / 2 * vx, last[1] + w1 * uy - h1 / 2 * vy],
            [last[0] + w1 * ux + h1 / 2 * vx, last[1] + w1 * uy + h1 / 2 * vy],
            [first[0] - w0 * ux + h0 / 2 * vx, first[1] - w0 * uy + h0 / 2 * vy],
        ],
        dtype=np.float64,
    )


def _grid_boxes(
    layout: Layout,
    wheels: npt.ArrayLike,
    *,
    dx: npt.ArrayLike = 0.0,
    dy: npt.ArrayLike = 0.0,
    size: npt.ArrayLike = 1.0,
) -> Floats:
    """Return boxes shifted/scaled around wheel positions in rectified coordinates."""
    wheel, dx_a, dy_a, size_a = np.meshgrid(wheels, dx, dy, size, indexing="ij")
    w, h = layout.digit_w * size_a, layout.reg_h * size_a
    cx = (
        layout.pad_x + layout.digit_w / 2 + wheel * layout.pitch + dx_a * layout.digit_w
    )
    cy = layout.pad_y + layout.reg_h / 2 + dy_a * layout.reg_h
    return np.stack([cx - w / 2, cy - h / 2, w, h], axis=-1).astype(np.float32)


def _center(
    shown: Floats,
    moves: npt.NDArray[np.float64],
    sizes: npt.NDArray[np.float64],
    proof: Floats,
    bends: int = 0,
) -> tuple[float, float, float, float]:
    """Return expected shift, stretch, taper, and scale keeping digits readable."""
    count, steps = len(shown), len(moves)
    shown = np.moveaxis(_smooth(np.moveaxis(shown, 1, 0)), 0, 1)
    along = np.linspace(-1, 1, count)[:, None, None, None]
    move, longer, bend = np.meshgrid(
        np.arange(steps),
        np.arange(steps) - steps // 2,
        np.arange(-bends, bends + 1),
        indexing="ij",
    )
    index = np.rint(move + along * longer + (1 - along**2) * bend).astype(int)
    inside = ((index >= 0) & (index < steps)).all(axis=0)[..., None]
    wheel = np.arange(count)[:, None, None, None]
    moved = shown[wheel, index.clip(0, steps - 1)]
    score = np.where(inside, (moved * proof).max(axis=-1).sum(axis=0), 0)
    best = np.unravel_index(score.argmax(), score.shape)
    digit = (moved[(slice(None), *best)] * proof).argmax(axis=-1)
    likely = moved[np.arange(count), ..., digit].prod(axis=0) * inside + TINY
    likely /= likely.sum()
    step = float(moves[1] - moves[0])
    return (
        float((likely.sum(axis=(1, 2, 3)) * moves).sum()),
        float((likely.sum(axis=(0, 2, 3)) * moves).sum()),
        float((likely.sum(axis=(0, 1, 3)) * bend[0, 0]).sum() * step),
        math.exp(float((likely.sum(axis=(0, 1, 2)) * np.log(sizes)).sum())),
    )


def _snap_sideways(
    recognizer: Recognizer, picture: Picture, quad: Matrix, digits: int, bends: int
) -> Matrix:
    """Refine horizontal placement, spacing, and optional perspective taper."""
    layout = rectified_layout(to_corners(quad), digits)
    mat = homography(layout.dst_quad, quad)
    view = warp(picture, mat, layout.size)
    moves = np.linspace(-0.6, 0.6, 13)
    boxes = _grid_boxes(layout, np.arange(digits), dx=moves)
    shown = recognizer.read(view, boxes)[:, :, 0]
    still = float((recognizer.read_still(view, boxes[-1]) * PROOF).max()) > STILL
    count = digits if still else digits - 1
    half, left = (count - 1) / 2, digits - count
    move, longer, bend, _ = _center(shown[:count], moves, np.ones(1), PROOF, bends)
    mid_x = (
        layout.pad_x
        + layout.reg_w / 2
        + (move + bend) * layout.digit_w
        - left / 2 * layout.pitch
    )
    mid_y = layout.pad_y + layout.reg_h / 2
    reach = max(half * layout.pitch + longer * layout.digit_w, layout.digit_w)
    far = bend * layout.digit_w / reach**2
    first_off, last_off = -reach, reach * (1 + left / max(half, 0.5))
    f_den = max(1 + far * first_off, 0.4)
    l_den = max(1 + far * last_off, 0.4)
    refined = _quad_from_ends(
        (mid_x + first_off / f_den, mid_y),
        (mid_x + last_off / l_den, mid_y),
        (layout.reg_h / f_den, layout.reg_h / l_den),
    )
    return transform_points(mat, refined)


def _snap_vertical(
    recognizer: Recognizer, picture: Picture, quad: Matrix, digits: int
) -> Matrix:
    """Refine digit height, vertical offset, and slight tilt."""
    layout = rectified_layout(to_corners(quad), digits)
    mat = homography(layout.dst_quad, quad)
    view = warp(picture, mat, layout.size)
    wheels = np.arange(digits - 1)
    sizes = 2 ** np.linspace(-0.4, 0.4, 5)
    moves = np.linspace(-0.3, 0.3, 7)
    boxes = _grid_boxes(layout, wheels, dy=moves, size=sizes)
    move, slope, _, scale = _center(
        recognizer.read(view, boxes)[:, 0], moves, sizes, np.sign(PROOF)
    )
    mid_y = layout.pad_y + layout.reg_h / 2
    x0 = layout.pad_x + layout.digit_w / 2
    x1 = layout.pad_x + layout.reg_w - layout.digit_w / 2
    half = max((digits - 2) / 2, 0.5)
    y0 = mid_y + (move - slope) * layout.reg_h
    y1 = mid_y + (move + (1 + 1 / half) * slope) * layout.reg_h
    h = layout.reg_h * scale
    return transform_points(mat, _quad_from_ends((x0, y0), (x1, y1), (h, h)))


def _snap(
    recognizer: Recognizer, picture: Picture, quad: Matrix, digits: int, bends: int
) -> Matrix:
    quad = _snap_sideways(recognizer, picture, quad, digits, bends)
    quad = _snap_vertical(recognizer, picture, quad, digits)
    return _snap_sideways(recognizer, picture, quad, digits, bends)


def _missed(recognizer: Recognizer, picture: Picture, quad: Matrix, digits: int) -> int:
    """Return -1, 0, or +1 if the register is shifted by one wheel."""
    layout = rectified_layout(to_corners(quad), digits)
    view = warp(picture, homography(layout.dst_quad, quad), layout.size)
    moves = (-0.2, 0.0, 0.2)
    boxes = _grid_boxes(layout, np.arange(-2, digits + 2), dx=moves, dy=moves)
    proof = (recognizer.read(view, boxes) * PROOF).max(axis=-1).mean(axis=(1, 2, 3))
    scores = [
        float(
            proof[left + 1 : left + digits].sum()
            - proof[left]
            - proof[left + digits + 1]
        )
        for left in range(3)
    ]
    return int(np.argmax(scores)) - 1


def _slide(quad: Matrix, digits: int, offset: int) -> Matrix:
    """Shift a register quad by `offset` wheel pitches along its horizontal axis."""
    layout = rectified_layout(to_corners(quad), digits)
    mat = homography(layout.dst_quad, quad)
    shift = offset * layout.pitch
    shifted = layout.dst_quad + np.array([shift, 0.0])
    return transform_points(mat, shifted)


def snap_quad(
    recognizer: Recognizer, picture: Picture, corners: Corners, digits: int
) -> tuple[Corners, bool]:
    """Gently center a manually placed register on nearby digits without jumping far."""
    orig = np.asarray(corners, dtype=np.float64)
    layout = rectified_layout(corners, digits)
    mat = homography(layout.dst_quad, orig)
    snapped_in_view = _snap(
        recognizer, warp(picture, mat, layout.size), layout.dst_quad, digits, bends=0
    )
    max_move = float(np.linalg.norm(snapped_in_view - layout.dst_quad, axis=1).max())
    new_h = (
        float(
            np.linalg.norm(snapped_in_view[3] - snapped_in_view[0])
            + np.linalg.norm(snapped_in_view[2] - snapped_in_view[1])
        )
        / 2.0
    )
    if max_move > layout.pitch * 0.65 or not (0.85 <= new_h / layout.reg_h <= 1.25):
        return corners, False

    mapped = transform_points(mat, snapped_in_view)
    mapped_corners = to_corners(mapped)
    check_layout = rectified_layout(mapped_corners, digits)
    check_view = warp(
        picture, homography(check_layout.dst_quad, mapped), check_layout.size
    )
    shown = recognizer.read_steady(check_view, check_layout.boxes[:-1])[:, :NOT_A_DIGIT]
    if int((shown.max(axis=1) >= READABLE).sum()) < max(3, digits - 2):
        return corners, False
    return mapped_corners, True


def detect_register(
    recognizer: Recognizer,
    picture: Picture,
    digits: int,
    *,
    rot90: int = 0,
    fine_deg: float = 0.0,
    crop: Crop = (0.0, 0.0, 1.0, 1.0),
) -> Corners | None:
    """Detect a register within the Step 1 prepared crop at the prepared orientation."""
    crop_img, crop_to_base = frame_crop(picture, rot90, fine_deg, crop)
    out_w = crop_img.shape[1]
    finest = digits * WIDTH / out_w * 2 ** ((SIZES - 1) / 2)
    looks = _scan(recognizer, crop_img, finest)
    candidates = _candidates(digits, finest, looks)
    candidates.sort(key=lambda item: item[0], reverse=True)

    best_quad: Matrix | None = None
    best_score = -1.0
    for good, cand in candidates[:2]:
        if good < (digits - 1) / 2.5:
            break
        quad = _snap(recognizer, crop_img, cand, digits, bends=6)
        if shift := _missed(recognizer, crop_img, quad, digits):
            quad = _snap(
                recognizer, crop_img, _slide(quad, digits, shift), digits, bends=6
            )
        if (quad < 0).any() or (quad > crop_img.shape[1::-1]).any():
            continue
        # A hard crop edge can look like an extra 1. Check the original pixels.
        quad = transform_points(crop_to_base, quad)
        layout = rectified_layout(to_corners(quad), digits)
        view = warp(picture, homography(layout.dst_quad, quad), layout.size)
        if not recognizer.matches_count(view, layout.boxes):
            continue
        shown = recognizer.read_steady(view, layout.boxes[:-1])[:, :NOT_A_DIGIT]
        score = float(shown.max(axis=1).min())
        if score >= READABLE and score > best_score:
            best_score, best_quad = score, quad

    return None if best_quad is None else to_corners(best_quad)
