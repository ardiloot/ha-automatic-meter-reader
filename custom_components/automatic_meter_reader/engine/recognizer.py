"""Tell which digits a picture shows, with NumPy only.

The network is trained in https://github.com/ardiloot/meter-digits-recognizer.
"""

from functools import cache, reduce
from importlib.resources import files

import numpy as np
import numpy.typing as npt
from PIL import Image

from .picture import Picture

type Floats = npt.NDArray[np.float32]

WIDTH, HEIGHT = 20, 32  # of the pictures the network was trained with
STEP = 8  # pixels between two windows of a scan
NOT_A_DIGIT = 10
# A wrong total is worse than none, so a digit must be this certain
SURE = 0.9
# Enough for read_still, a wheel that turns is far below it
STILL = 0.7


def _resize(picture: Picture | Floats, width: int, height: int) -> Floats:
    image = Image.fromarray(np.ascontiguousarray(picture))
    return np.asarray(
        image.resize((width, height), Image.Resampling.BILINEAR), dtype=np.float32
    )


def _gray(pictures: Floats) -> Floats:
    gray: Floats = pictures @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    return gray


def _stretch(pictures: Floats, dark: Floats, bright: Floats) -> Floats:
    """Use the full contrast. The network misreads dark pictures otherwise."""
    dark, bright = dark[..., None], bright[..., None]
    full: Floats = np.clip((pictures - dark) / np.maximum(bright - dark, 1), 0, 1)
    return full


def _around(blocks: Floats, pick: np.ufunc) -> Floats:
    """Return the lowest or highest value of the 5x5 blocks around every block."""
    padded = np.pad(blocks, 2, mode="edge")
    height, width = blocks.shape
    return reduce(
        pick,
        (padded[y : y + height, x : x + width] for y in range(5) for x in range(5)),
    )


def _convolve(x: Floats, weights: Floats, bias: Floats) -> Floats:
    """Apply a 3x3 convolution and ReLU."""
    count, height, width, channels = x.shape
    padded = np.pad(x, ((0, 0), (1, 1), (1, 1), (0, 0)))
    out = np.empty((count, height, width, len(bias)), dtype=np.float32)
    # A few rows at a time, that is faster and needs less memory
    for top in range(0, height, 8):
        rows = min(8, height - top)
        windows = np.stack(
            [
                padded[:, top + dy : top + dy + rows, dx : dx + width]
                for dy in range(3)
                for dx in range(3)
            ],
            axis=3,
        )
        values = windows.reshape(-1, 9 * channels) @ weights + bias
        out[:, top : top + rows] = np.maximum(values, 0).reshape(count, rows, width, -1)
    return out


def _pool(x: Floats) -> Floats:
    """Keep the largest of every 2x2 values."""
    x = x[:, : x.shape[1] // 2 * 2, : x.shape[2] // 2 * 2]
    rows = np.maximum(x[:, ::2], x[:, 1::2])
    return np.maximum(rows[:, :, ::2], rows[:, :, 1::2])


class Recognizer:
    """The trained network."""

    def __init__(self) -> None:
        """Load the network."""
        model_file = files("meter_digits_recognizer").joinpath("model.npz")
        with model_file.open("rb") as raw, np.load(raw) as model:
            weights = [model[f"conv{i}_w"] for i in range(6)]
            weights[0] = weights[0][:, ::-1]  # trained on BGR, the pictures are RGB
            self._layers = [
                (w.transpose(2, 3, 1, 0).reshape(-1, w.shape[0]), model[f"conv{i}_b"])
                for i, w in enumerate(weights)
            ]
            self._weights = model["fc_w"].reshape(-1, 128, 4, 2).transpose(2, 3, 1, 0)
            self._bias = model["fc_b"]

    def _windows(self, x: Floats) -> Floats:
        """Return the probability of 0 to 9 and NOT_A_DIGIT for every window."""
        for index, layer in enumerate(self._layers):
            x = _convolve(x, *layer)
            if index % 2:
                x = _pool(x)
        scores = self._bias + sum(
            x[:, dy : x.shape[1] - 3 + dy, dx : x.shape[2] - 1 + dx]
            @ self._weights[dy, dx]
            for dy in range(4)
            for dx in range(2)
        )
        scores = np.exp(scores - scores.max(axis=-1, keepdims=True))
        shares: Floats = scores / scores.sum(axis=-1, keepdims=True)
        return shares

    def read(self, picture: Picture, boxes: Floats) -> Floats:
        """Return the probabilities for boxes (x, y, width, height) on a picture."""
        limit = np.array(picture.shape[1::-1]) - 1
        corner, size = boxes.reshape(-1, 4)[:, :2], boxes.reshape(-1, 4)[:, 2:]
        start = np.rint(corner).clip(0, limit).astype(int)
        end = np.rint(corner + size).clip(start + 1, limit + 1).astype(int)
        results = np.empty((len(start), NOT_A_DIGIT + 1), dtype=np.float32)
        for first in range(0, len(start), 16):
            part = slice(first, first + 16)
            x = np.stack(
                [
                    _resize(picture[y0:y1, x0:x1], WIDTH, HEIGHT)
                    for (x0, y0), (x1, y1) in zip(start[part], end[part], strict=True)
                ]
            )
            gray = _gray(x).reshape(len(x), -1)
            dark = gray.min(axis=1)
            # The flash can leave a bright spot on a digit
            bright = np.percentile(gray, 90, axis=1).astype(np.float32)
            x = _stretch(x, dark[:, None, None], bright[:, None, None])
            results[part] = self._windows(x)[:, 0, 0]
        return results.reshape(*boxes.shape[:-1], -1)

    def read_steady(
        self, picture: Picture, boxes: Floats
    ) -> tuple[npt.NDArray[np.intp], Floats]:
        """Return the digit in every box, and how sure it is.

        A digit that changes when its box moves a little was only a guess.
        """
        moves = np.zeros((5, 3, 4), dtype=np.float32)
        moves[..., 0], moves[..., 1] = np.meshgrid(
            (-0.1, 0, 0.1), (-0.2, -0.1, 0, 0.1, 0.2)
        )
        moved = boxes[:, None, None] + moves * np.tile(boxes[:, None, None, 2:], 2)
        shown = self.read(picture, moved)
        heights = [np.median(shown[:, top : top + 3], axis=(1, 2)) for top in range(3)]
        digits = heights[1].argmax(axis=1)
        # The wheels have some play, so a digit can be clearer a little higher or lower.
        # But no other digit may be likely, a 2 without its lower end looks like a 7.
        likely = np.max(heights, axis=0)[:, :NOT_A_DIGIT]
        second, best = np.sort(likely, axis=1)[:, -2:].T
        sure = np.where(likely.argmax(axis=1) == digits, best - second, 0)
        return digits, sure

    def read_still(self, picture: Picture, boxes: Floats) -> Floats:
        """Return the probabilities for wheels that can be turning.

        Two halves of digits can look like another one. But a real digit stays the same
        for a while when its box moves up, or when it moves down.
        """
        moves = np.zeros((2, 2, 4), dtype=np.float32)
        moves[..., 1] = (-0.3, -0.15), (0.15, 0.3)
        sizes = np.tile(boxes[..., None, None, 2:], 2)
        moved = boxes[..., None, None, :] + moves * sizes
        still: Floats = self.read(picture, moved).min(axis=-2).max(axis=-2)
        return still

    def has_wheel(self, picture: Picture, boxes: Floats) -> npt.NDArray[np.bool_]:
        """A turning wheel can show different digits at different heights."""
        moves = np.zeros((3, 3, 4), dtype=np.float32)
        moves[..., 0], moves[..., 1] = np.meshgrid((-0.2, 0, 0.2), (-0.3, 0, 0.3))
        moved = boxes[:, None, None] + moves * np.tile(boxes[:, None, None, 2:], 2)
        digits = self.read(picture, moved)[..., :NOT_A_DIGIT]
        present: npt.NDArray[np.bool_] = digits.max(axis=-1).mean(axis=(1, 2)) >= 0.5
        return present

    def matches_count(self, picture: Picture, boxes: Floats) -> bool:
        """Check for a wheel at both ends and no extra wheel on either side."""
        ends = boxes[[0, 0, -1, -1]]
        pitch = boxes[1, 0] - boxes[0, 0]
        ends[0, 0] -= pitch
        ends[-1, 0] += pitch
        before, first, last, after = self.has_wheel(picture, ends)
        return bool(first and last and not before and not after)

    def scan(self, picture: Picture, scale: float) -> Floats:
        """Return the probabilities for windows all over a picture."""
        height, width = (
            max(int(size * scale) // STEP * STEP, HEIGHT) for size in picture.shape[:2]
        )
        x = _resize(picture, width, height)
        blocks = _gray(x).reshape(height // STEP, STEP, width // STEP, STEP)
        dark, bright = (
            _resize(_around(edge, pick), width, height)
            for edge, pick in (
                (blocks.min(axis=(1, 3)), np.minimum),
                (blocks.max(axis=(1, 3)), np.maximum),
            )
        )
        shown: Floats = self._windows(_stretch(x, dark, bright)[None])[0]
        return shown


@cache
def get_recognizer() -> Recognizer:
    """Return the network, loaded once for all meters."""
    return Recognizer()
