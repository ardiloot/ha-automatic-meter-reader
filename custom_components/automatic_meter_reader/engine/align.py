"""Find the calibrated view again when the camera moved a little."""

from itertools import product
import math

import numpy as np
from PIL import Image, ImageFilter

from .geometry import Corners, Layout, Matrix, homography, warp
from .picture import Picture
from .recognizer import Floats

# Below this, it is another view instead of one that moved
MIN_MATCH = 0.65


class _View:
    """The calibrated view in one size.

    Inverse compositional image alignment (Baker and Matthews).
    """

    def __init__(
        self, photo: Picture, place: Matrix, layout: Layout, step: int, scale: float
    ) -> None:
        """Prepare everything that only depends on the calibrated view."""
        self._step, self._factor = step, max(1, round(step * scale))
        self._size = layout.width // step, layout.height // step
        view = self._cut_out(self.shrink(photo), place[None])[0]
        view = np.where(view == 0, np.nan, view)  # Next to the photo
        dy, dx = np.gradient(view, step)
        x, y = np.meshgrid(*((np.arange(count) + 0.5) * step for count in self._size))
        away = -(dx * x + dy * y)
        # How the view changes when the camera moves, and with more contrast
        changes = np.stack(
            [dx * x, dx * y, dx, dy * x, dy * y, dy, away * x, away * y, view], axis=-1
        )
        # Leave out the digits, they change with every reading
        margin = layout.reg_h / 4
        self._use = ~np.isnan(changes).any(axis=-1) & (
            (np.abs(x - layout.width / 2) > layout.reg_w / 2 + margin)
            | (np.abs(y - layout.height / 2) > layout.reg_h / 2 + margin)
        )
        if self._use.mean() < 0.2:
            self._use[:] = False  # Too little to go by
        changes = changes[self._use] / (np.linalg.norm(view[self._use]) or 1)
        self._view, self._solve = changes[:, 8], np.linalg.pinv(changes).T

    def shrink(self, photo: Picture) -> Floats:
        """Return how bright a photo is compared with what is around, in a smaller size.

        The brightness itself is no help, because the flash moves with the camera.
        """
        image = Image.fromarray(np.ascontiguousarray(photo)).convert("L")
        image = image.reduce(self._factor)
        around = image.filter(ImageFilter.BoxBlur(8))
        bright, usual = (np.asarray(i, dtype=np.float32) + 8 for i in (image, around))
        contrast: Floats = np.log(bright / usual)
        return contrast

    def _cut_out(self, small: Floats, places: Matrix) -> Floats:
        to_small = np.diag([1 / self._factor, 1 / self._factor, 1])
        to_layout = np.diag([self._step, self._step, 1])
        places = to_small @ places @ to_layout
        return np.array([warp(small, place, self._size) for place in places])

    def look(self, small: Floats, places: Matrix) -> tuple[Matrix, Matrix]:
        """Return how well each place matches (0 to 1), and what is different there."""
        views = self._cut_out(small, places)[:, self._use]
        views /= np.linalg.norm(views, axis=1, keepdims=True).clip(1e-9)
        # With nothing to compare, every place is fine
        match = (views @ self._view).clip(0) if views.size else np.ones(len(places))
        return match, views - self._view * (views != 0)

    def find(self, small: Floats, places: Matrix) -> tuple[Matrix, Matrix]:
        """Improve places step by step, and return the best ones with their match."""
        best, best_match = places, np.zeros(len(places))
        for _ in range(12):
            match, difference = self.look(small, places)
            better = match > best_match + 1e-4
            if not better.any():
                break
            best = np.where(better[:, None, None], places, best)
            best_match = np.where(better, match, best_match)
            change = difference @ self._solve
            change[:, 8] = 0  # More contrast does not move it
            places = places @ np.linalg.inv(np.eye(3) + change.reshape(-1, 3, 3))
        return best, best_match


class Aligner:
    """Finds the calibrated view on pictures of a camera that moved a little."""

    def __init__(self, photo: Picture, corners: Corners, layout: Layout) -> None:
        """Prepare for other photos, from the calibrated one."""
        self._unmoved = homography(layout.dst_quad, corners)
        scale = math.dist(corners[0], corners[3]) / layout.reg_h
        self._views = [
            _View(photo, self._unmoved, layout, step, scale) for step in (16, 8, 4)
        ]
        center = np.eye(3)
        center[:2, 2] = layout.width / 2, layout.height / 2
        # Turned, closer or farther away, and shifted. A camera that is mounted again is
        # never exactly where it was.
        self._starts = np.array(
            [
                self._unmoved
                @ center
                @ [
                    [size * math.cos(turn), -size * math.sin(turn), right],
                    [size * math.sin(turn), size * math.cos(turn), down],
                    [0, 0, 1],
                ]
                @ np.linalg.inv(center)
                for turn, size, right, down in product(
                    np.radians((-10, 0, 10)),
                    (0.87, 1, 1.15),
                    np.arange(-1.5, 2, 0.5) * layout.pitch,
                    np.arange(-1, 1.5, 0.5) * layout.pitch,
                )
            ]
        )

    def align(self, photo: Picture) -> tuple[Matrix, float]:
        """Return where the layout is on a photo, and how well that matches (0 to 1)."""
        places = self._starts
        # Keep several places, because a meter can look much the same one digit further
        for view, keep in zip(self._views, (8, 8, 1), strict=True):
            small = view.shrink(photo)
            order = np.argsort(-view.look(small, places)[0])[:keep]
            # A coarse look can miss that the camera did not move
            places = np.concatenate([self._unmoved[None], places[order]])
            places, match = view.find(small, places)
        best = int(match.argmax())
        return places[best], float(match[best])
