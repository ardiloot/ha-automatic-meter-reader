"""Find the calibrated view again when the camera moved a little."""

import math

import numpy as np
import numpy.typing as npt
from PIL import Image

from .picture import Picture
from .recognizer import WIDTH, Floats

type _Floats = npt.NDArray[np.float64]

# Below this, it is another view instead of one that moved
MIN_MATCH = 0.3


def _shrink(picture: Picture, factor: int) -> _Floats:
    image = Image.fromarray(np.ascontiguousarray(picture)).convert("L")
    return np.asarray(image.reduce(factor), dtype=np.float64)


def _sample(
    picture: _Floats, x: _Floats, y: _Floats
) -> tuple[_Floats, npt.NDArray[np.bool_]]:
    """Return the picture between its pixels, and where it has any."""
    height, width = picture.shape
    left, top = np.floor(x).astype(np.intp), np.floor(y).astype(np.intp)
    inside = (left >= 0) & (left < width - 1) & (top >= 0) & (top < height - 1)
    fx, fy = (x - left)[inside], (y - top)[inside]
    left, top = left[inside], top[inside]
    upper = picture[top, left] * (1 - fx) + picture[top, left + 1] * fx
    lower = picture[top + 1, left] * (1 - fx) + picture[top + 1, left + 1] * fx
    values = upper * (1 - fy) + lower * fy
    photo = values > 0
    inside[inside] = photo
    return values[photo], inside


def _within(photo: Picture, factor: int) -> npt.NDArray[np.bool_]:
    """Return where a view shows the photo, and not the black next to it."""
    inside = np.pad(_shrink(photo, factor) == 255, 1)
    # Without the border, because that is an edge too
    around = [np.roll(inside, step, axis) for axis in (0, 1) for step in (-1, 1)]
    whole: npt.NDArray[np.bool_] = np.logical_and.reduce(around)[1:-1, 1:-1]
    return whole


def _normalize(values: _Floats) -> tuple[_Floats, float]:
    values = values - values.mean()
    norm = float(np.linalg.norm(values)) or 1.0
    return values / norm, norm


class _View:
    """The calibrated view in one size.

    Inverse compositional image alignment (Baker and Matthews) with the correlation
    as target, so a change in light does not matter.
    """

    def __init__(
        self, view: Picture, photo: Picture, boxes: Floats, factor: int
    ) -> None:
        """Prepare everything that only depends on the calibrated view."""
        self._factor = factor
        small = _shrink(view, factor)
        # Leave out the digits, they change with every reading
        margin = boxes[0, 3] / 4
        left, top = np.maximum(boxes[0, :2] - margin, 0) // factor
        right, bottom = (boxes[-1, :2] + boxes[-1, 2:] + margin) // factor + 1
        self._use = _within(photo, factor)
        self._use[int(top) : int(bottom), int(left) : int(right)] = False
        rows, columns = np.nonzero(self._use)
        x, y = columns.astype(np.float64), rows.astype(np.float64)
        self._x, self._y = x, y
        self._values = small[self._use]
        dx, dy = self._edges(small)
        self._steepest = np.column_stack([dx * x, dy * x, dx * y, dy * y, dx, dy])

    def _edges(self, small: _Floats) -> _Floats:
        down_right: _Floats = np.asarray(np.gradient(small))[:, self._use]
        return down_right[::-1]

    def compare(self, view: Picture) -> float:
        """Return how well the edges of a view match (0 to 1).

        The brightness alone also matches for other views, a meter is often bright in
        the middle and dark around it.
        """
        if not self._use.any():
            return 1.0  # the picture shows nothing but the digits
        edges = self._edges(_shrink(view, self._factor))
        wanted = self._steepest[:, 4:].T
        norm = float(np.linalg.norm(edges) * np.linalg.norm(wanted)) or 1.0
        return max(float((edges * wanted).sum()) / norm, 0.0)

    def find(self, picture: Picture, start: _Floats) -> tuple[_Floats, float]:
        """Improve a position step by step, and return the best one with its match."""
        small = _shrink(picture, self._factor)
        scale = np.array([[1, 1, self._factor], [1, 1, self._factor], [1, 1, 1]])
        matrix = start / scale
        best, best_match = matrix, 0.0
        for _ in range(30):
            x, y = matrix[:2, :2] @ (self._x, self._y) + matrix[:2, 2:]
            values, inside = _sample(small, x, y)
            if 2 * inside.sum() <= len(inside):
                break
            values, _ = _normalize(values)
            wanted, norm = _normalize(self._values[inside])
            match = float(wanted @ values)
            if match > best_match:
                best, best_match = matrix, match
            steepest = self._steepest[inside]
            steepest -= steepest.mean(axis=0)
            step = np.linalg.lstsq(
                steepest.T @ steepest, steepest.T @ (values - wanted) * norm
            )[0]
            if np.abs(step[4:]).max() < 0.01:
                break
            update = np.eye(3)
            update[:2] += step.reshape(3, 2).T
            matrix = matrix @ np.linalg.inv(update)
        return best * scale, best_match


class Aligner:
    """Finds the calibrated view on pictures of a camera that moved a little."""

    def __init__(self, view: Picture, photo: Picture, boxes: Floats) -> None:
        """Prepare for the pictures. The view was in the middle of them.

        Where it shows the photo, `photo` is white. Next to that everything is black.
        """
        self._size = view.shape[1], view.shape[0]
        # A coarse look finds larger moves. The finest one is as fine as the digits are
        # looked at.
        self._views = [
            _View(view, photo, boxes, max(1, round(boxes[0, 2] / WIDTH * coarse)))
            for coarse in (12, 4, 1)
        ]

    def align(self, picture: Picture) -> tuple[_Floats, float]:
        """Return the alignment transform from reference to picture, and its match."""
        middle = np.array(self._size) / 2
        places = []
        for degrees in (0, -10, 10):
            sin, cos = math.sin(math.radians(degrees)), math.cos(math.radians(degrees))
            start = np.array([[cos, -sin, 0], [sin, cos, 0], [0, 0, 1]])
            start[:2, 2] = np.array(picture.shape[1::-1]) / 2 - start[:2, :2] @ middle
            places.append(start)
        unmoved = places[0]
        for view in self._views:
            matrix, _ = max(
                (view.find(picture, place) for place in places),
                key=lambda found: found[1],
            )
            places = [matrix]
        moved, still = (self._cut_out(picture, place) for place in (matrix, unmoved))
        match, match_still = (self._views[-1].compare(view) for view in (moved, still))
        # A reflection can lead it astray, although the camera did not move at all
        if match > max(match_still, MIN_MATCH):
            return matrix, match
        return unmoved, match_still

    def _cut_out(self, picture: Picture, matrix: _Floats) -> Picture:
        image = Image.fromarray(np.ascontiguousarray(picture)).transform(
            self._size,
            Image.Transform.AFFINE,
            tuple(matrix[:2].ravel()),
            Image.Resampling.BILINEAR,
        )
        return np.asarray(image)
