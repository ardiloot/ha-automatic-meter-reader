"""Tests for geometry, scoped detection, stabilization, reading, and filtering."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import cache
import io
import math

from meter_digits_recognizer import MeterDigitsRecognizer
from meters import METERS, RealMeter, photo
import numpy as np
from PIL import ExifTags, Image
import pytest

from custom_components.automatic_meter_reader.engine.align import MIN_MATCH
from custom_components.automatic_meter_reader.engine.detect import (
    _quad_from_ends,
    detect_register,
    snap_quad,
)
from custom_components.automatic_meter_reader.engine.filter import ReadingFilter
from custom_components.automatic_meter_reader.engine.geometry import (
    Corners,
    frame_crop,
    homography,
    rectified_layout,
    to_corners,
    warp,
)
from custom_components.automatic_meter_reader.engine.leak import Leak
from custom_components.automatic_meter_reader.engine.picture import (
    Picture,
    decode,
    encode,
    straighten,
)
from custom_components.automatic_meter_reader.engine.reader import (
    GREEN,
    RED,
    YELLOW,
    Reader,
    Reading,
    read_register,
)
from custom_components.automatic_meter_reader.engine.recognizer import (
    HEIGHT,
    NOT_A_DIGIT,
    WIDTH,
    Floats,
    get_recognizer,
)


def load(name: str) -> Picture:
    """Return the photo of a meter with the lens correction."""
    return straighten(decode(photo(METERS[name].photo)), METERS[name].wide_angle)


def two_taps(meter: RealMeter) -> Corners:
    """Return the boxes that the setup page draws after two taps."""
    top_left, top_right, bottom_right, bottom_left = np.array(meter.corners)
    along = (top_right - top_left) / math.dist(top_right, top_left)
    half_digit = 0.31 * math.dist(top_left, bottom_left) * along
    # A finger does not hit the middle exactly
    first = (top_left + bottom_left) / 2 + half_digit + (4, -5)
    last = (top_right + bottom_right) / 2 - half_digit + (-5, 4)
    height = 1.12 * math.dist(first, last) / (meter.digits - 1)
    return to_corners(_quad_from_ends(tuple(first), tuple(last), (height, height)))


@pytest.mark.parametrize(
    "name",
    [
        "water_upright",
        "water_sideways",
        "water_itron",
        "water_badger",
        "gas_dark",
        "gas_apator",
        "electricity_normal",
        "electricity_pafal",
    ],
)
def test_two_taps(name: str) -> None:
    """Test that tapping the first and the last digit is enough for any meter."""
    meter, picture = METERS[name], load(name)
    corners, snapped = snap_quad(
        get_recognizer(), picture, two_taps(meter), meter.digits
    )
    assert snapped
    reading = read_register(picture, corners, meter.digits, meter.decimals)
    assert reading.text[:-1] == meter.reading[:-1]
    assert reading.confidence > 0.9


@pytest.mark.parametrize("name", ["water_sideways", "gas_dark"])
def test_find_automatically(name: str) -> None:
    """Test finding the digits of a sideways meter without any taps."""
    meter, crop = METERS[name], (0.1, 0.3, 0.85, 0.25)
    corners = detect_register(
        get_recognizer(), load(name), 8, rot90=meter.rot90, crop=crop
    )
    assert corners is not None
    assert np.array(corners) == pytest.approx(np.array(meter.corners), abs=12)


def test_detect_wrong_count() -> None:
    """Test that a row with an extra wheel is not found, it shifts the decimal point."""
    picture, crop = load("water_upright"), (0.1, 0.15, 0.75, 0.3)
    assert detect_register(get_recognizer(), picture, 7, crop=crop) is None


def test_matches_count() -> None:
    """Test that there must be a wheel in the boxes at both ends, and none behind."""
    corners = METERS["water_upright"].corners
    layout = rectified_layout(corners, 8)
    row = warp(load("water_upright"), homography(layout.dst_quad, corners), layout.size)
    boxes, matches = layout.boxes, get_recognizer().matches_count
    beyond = boxes[-1:] + (layout.pitch, 0, 0, 0)
    assert matches(row, boxes)
    assert not matches(row, boxes[1:])
    assert not matches(row, boxes[:-1])
    assert not matches(row, np.concatenate([boxes, beyond]).astype(np.float32))


def test_detect_unclear_digit() -> None:
    """Test that a row is not found while one of its wheels is between two digits."""
    picture = load("water_upright").copy()
    wheel = picture[142:204, 325:368]
    wheel[:] = np.roll(wheel, 24, axis=0)
    crop = (0.1, 0.15, 0.75, 0.3)
    assert detect_register(get_recognizer(), picture, 8, crop=crop) is None


def test_partial_crop() -> None:
    """Small crops do not expand, and detection cannot extend past the crop."""
    picture = load("water_upright")
    cropped, _ = frame_crop(picture, 0, 0, (0.0, 0.0, 0.2, 0.08))
    assert np.array_equal(cropped, picture[:48, :160])
    assert (
        detect_register(get_recognizer(), picture, 8, crop=(0.0, 0.0, 0.67, 1.0))
        is None
    )


def seen_from(picture: Picture, turned: int, aside: int, above: int) -> Picture:
    """Simulate a camera viewing the meter from an odd angle."""
    height, width = picture.shape[:2]
    x, y = np.meshgrid(np.arange(width) - width / 2, np.arange(height) - height / 2)
    turned_, aside_, above_ = np.radians([turned, aside, above])
    sight = np.stack([x, y, np.full_like(x, width * 0.7)], axis=-1)
    right = np.array([np.cos(aside_), 0, np.sin(aside_)])
    away = np.array([-np.sin(aside_), 0, np.cos(aside_)])
    down = np.cos(above_) * np.array([0, 1, 0]) + np.sin(above_) * away
    normal = np.cross(right, down)
    middle = np.array([0, 0, width * 0.7])
    hit = sight * ((middle @ normal) / (sight @ normal))[..., None] - middle
    u, v = hit @ right, hit @ down
    turn = np.array(
        [[np.cos(turned_), np.sin(turned_)], [-np.sin(turned_), np.cos(turned_)]]
    )
    u, v = np.moveaxis(np.stack([u, v], axis=-1) @ turn.T, -1, 0)
    column, row = np.rint(u + width / 2), np.rint(v + height / 2)
    inside = (column >= 0) & (column < width) & (row >= 0) & (row < height)
    column, row = (np.where(inside, place, 0).astype(int) for place in (column, row))
    return np.where(inside[..., None], picture[row, column], 0).astype(np.uint8)


def test_detect_in_soft_crop_and_angle() -> None:
    """Test Step 1 rotation + soft crop + Step 2 scoped detection on an angled meter."""
    angled = seen_from(load("water_upright"), turned=-28, aside=22, above=10)
    corners = detect_register(
        get_recognizer(), angled, 8, fine_deg=26, crop=(0.1, 0.05, 0.85, 0.65)
    )
    assert corners is not None
    reading = read_register(angled, corners, 8, 3)
    assert reading.text.startswith("955.62")
    assert reading.confidence > 0.9


def test_step1_framing_independent_of_register() -> None:
    """Test Step 1 rotation and crop never disturb stored absolute register corners."""
    raw = photo("water_upright")
    reading = reader_for("water_upright").read(raw)
    calibration = METERS["water_upright"].calibration
    reframed = Reader(
        replace(calibration, rot90=90, fine_deg=18, crop=(0.15, 0.1, 0.6, 0.5))
    ).read(raw)
    assert reframed.text == reading.text == "955.629"
    assert reframed.confidences == reading.confidences
    assert reframed.alignment == reading.alignment


@pytest.mark.parametrize(
    "marks",
    [
        ((100, 420), (420, 420), (420, 480), (100, 480)),  # No digits here
        ((166, 118), (590, 117), (590, 227), (166, 229)),  # Much too high
    ],
)
def test_snap_does_not_jump(marks: Corners) -> None:
    """Test that marks which do not fit stay as the user made them."""
    kept, snapped = snap_quad(get_recognizer(), load("water_upright"), marks, 8)
    assert not snapped
    assert kept == marks


def test_detect_in_the_dark() -> None:
    """Test that a black picture has no digits."""
    dark = np.zeros((600, 800, 3), dtype=np.uint8)
    assert detect_register(get_recognizer(), dark, 8) is None


@cache
def reader_for(name: str) -> Reader:
    """Return a Reader for the photos of a meter."""
    return Reader(METERS[name].calibration)


@cache
def straight_reader(name: str = "water_upright") -> Reader:
    """Return a Reader for photos that already have the lens correction."""
    straight = replace(
        METERS[name].calibration, picture=encode(load(name)), wide_angle=False
    )
    return Reader(straight)


@pytest.mark.parametrize("name", METERS)
def test_moved_with_less_light(name: str) -> None:
    """Test that every meter is still read when the camera and the light changed."""
    moved = Image.fromarray(load(name)).rotate(4, translate=(12, -9))
    darker = (np.asarray(moved) * 0.6).astype(np.uint8)
    reading = straight_reader(name).read(encode(darker))
    assert reading.text[:-1] == METERS[name].reading[:-1]
    assert reading.confidence > 0.9


@pytest.mark.parametrize(("degrees", "move"), [(-7, (-40, 30)), (7, (14, -9))])
def test_camera_moved(degrees: int, move: tuple[int, int]) -> None:
    """Test stabilization compensates for larger camera shifts and rotation."""
    moved = Image.fromarray(load("water_upright")).rotate(degrees, translate=move)
    reading = straight_reader().read(encode(np.asarray(moved)))
    assert reading.text.startswith("955.62")
    assert reading.confidence > 0.9


@pytest.mark.parametrize(
    ("name", "move"), [("gas_turning_2", (0, -50)), ("electricity_pafal", (60, 0))]
)
def test_camera_moved_by_one_digit(name: str, move: tuple[int, int]) -> None:
    """Test meters that look much the same one digit further."""
    moved = Image.fromarray(load(name)).rotate(2, translate=move)
    reading = straight_reader(name).read(encode(np.asarray(moved)))
    assert reading.text[:-1] == METERS[name].reading[:-1]
    assert reading.confidence > 0.9


@pytest.mark.parametrize(("aside", "above"), [(-10, 0), (10, 0), (6, -8)])
def test_camera_tilted(aside: int, above: int) -> None:
    """Test a camera that sees the meter from another side than during setup."""
    tilted = seen_from(load("water_upright"), turned=3, aside=aside, above=above)
    reading = straight_reader().read(encode(tilted))
    assert reading.text.startswith("955.62")
    assert reading.confidence > 0.9


def test_other_digits() -> None:
    """Test that photos match just as well when the digits changed."""
    picture = load("water_upright").copy()
    picture[146:200, 170:586] = picture[146:200, 170:586][:, ::-1]
    assert straight_reader().read(encode(picture)).alignment > 0.98


def test_light_changed() -> None:
    """Test that a light from another side does not pull the boxes off the digits."""
    moved = Image.fromarray(load("water_upright")).rotate(2, translate=(9, 6))
    light = np.linspace(0.3, 1.5, 800)[:, None]
    lit = (np.asarray(moved) * light).clip(0, 255).astype(np.uint8)
    reading = straight_reader().read(encode(lit))
    assert reading.text.startswith("955.62")
    assert reading.confidence > 0.9


def has_color(picture: bytes, color: tuple[int, int, int]) -> bool:
    """Return whether there are boxes in this color."""
    difference = np.abs(decode(picture).astype(int) - color).max(axis=-1)
    return int((difference < 60).sum()) > 50


def test_picture_shows_unclear_digits() -> None:
    """Test that clear digits are green, and those below the limit are red."""
    raw, calibration = photo("water_upright"), METERS["water_upright"].calibration
    picture = reader_for("water_upright").read(raw).picture
    assert has_color(picture, GREEN)
    assert not has_color(picture, RED)
    assert not has_color(picture, YELLOW)
    picture = Reader(calibration, readable=1.1).read(raw).picture
    assert has_color(picture, RED)
    assert not has_color(picture, GREEN)


def test_picture_shows_the_move() -> None:
    """Test the blue line where the digits were, after the meter moved down."""
    moved = Image.fromarray(load("water_upright")).rotate(0, translate=(0, 25))
    picture = decode(straight_reader().read(encode(np.asarray(moved))).picture)
    red, _, blue = np.moveaxis(picture.astype(int), -1, 0)
    line = np.nonzero(blue - red > 100)[0]
    assert len(line) > 100
    # The digits are always in the middle
    assert line.mean() < len(picture) / 2 - 20


def test_time_on_picture() -> None:
    """Test that the time is in the lower left corner, also without digits."""
    for name in ("water_upright", "gas_dark"):
        reader, raw = reader_for("water_upright"), photo(name)
        plain, stamped = (
            decode(reader.read(raw, stamp).picture).astype(int)
            for stamp in ("", "2026-12-26 23:33:29")
        )
        rows, columns = np.nonzero(np.abs(stamped - plain).max(axis=2) > 60)
        height, width = plain.shape[:2]
        assert len(rows) > 500
        assert rows.min() > height * 0.88
        assert columns.max() < width * 0.33


def test_other_view_and_fallback_picture() -> None:
    """Test unrelated views fail alignment and produce the full-picture fallback."""
    picture, reader = load("water_upright"), reader_for("water_upright")
    for other in (np.rot90(picture, 2), picture[::2, ::2], picture[:100, :100]):
        reading = reader.read(encode(other))
        assert reading.alignment < MIN_MATCH
        assert reading.confidence < 0.9
        # Fallback diagnostic picture is the full view, not the rectified register crop
        assert decode(reading.picture).shape[:2] == other.shape[:2]


def test_nothing_around_the_digits() -> None:
    """Test a tight picture showing only the counter."""
    counter = load("water_upright")[150:220, 165:600]
    raw = encode(counter)
    corners: Corners = ((4.0, 4.0), (428.0, 4.0), (428.0, 64.0), (4.0, 64.0))
    calibration = METERS["water_upright"].calibration
    tight = replace(calibration, picture=raw, wide_angle=False, corners=corners)
    reading = Reader(tight).read(raw)
    assert reading.text == "955.629"
    assert reading.alignment == 1


def test_last_wheel_turning(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that a last wheel between two digits is no digit, and counts as 0."""
    reading = reader_for("gas_turning_2").read(photo("gas_turning_2"))
    assert (reading.text, reading.value) == ("254.98x", 254.98)
    # Also when it looks like a digit, but is not one a little higher or lower
    monkeypatch.setattr(get_recognizer(), "read_still", lambda *_: np.zeros(11))
    reading = reader_for("water_upright").read(photo("water_upright"))
    assert (reading.text, reading.value) == ("955.62x", 955.62)
    assert has_color(reading.picture, YELLOW)


def test_same_answers_as_the_package() -> None:
    """Test that the network works here as in its own package, which wants BGR."""
    digits = []
    for name in ("water_upright", "electricity_pafal"):
        corners, count = METERS[name].corners, METERS[name].digits
        layout = rectified_layout(corners, count)
        row = warp(load(name), homography(layout.dst_quad, corners), layout.size)
        for x, y, width, height in layout.boxes.round().astype(int):
            digit = Image.fromarray(row[y : y + height, x : x + width])
            digits.append(np.asarray(digit.resize((WIDTH, HEIGHT))))
    expected, sure = MeterDigitsRecognizer().run([digit[..., ::-1] for digit in digits])
    pictures = np.stack(digits).astype(np.float32) / np.float32(255)
    shown = get_recognizer()._windows(pictures)[:, 0, 0]
    assert shown.argmax(axis=1).tolist() == expected.tolist()
    assert shown.max(axis=1) == pytest.approx(sure, abs=1e-3)


def test_guess(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that a digit counts only if it stays the same when its box moves a bit."""
    box = np.array([[100, 50, 40, 64]], dtype=np.float32)

    def read(_: Picture, boxes: Floats) -> Floats:
        exact = np.isclose(boxes, box).all(axis=-1)
        return np.eye(11, dtype=np.float32)[np.where(exact, 3, 8)]

    recognizer = get_recognizer()
    monkeypatch.setattr(recognizer, "read", read)
    digits, sure = recognizer.read_steady(load("gas_dark"), box)
    assert (digits, sure) == (8, 1)


@pytest.mark.parametrize(
    ("here", "digit", "sure"),
    [({9: 0.7, 8: 0.3}, 9, 0.65), ({NOT_A_DIGIT: 1}, NOT_A_DIGIT, 0)],
)
def test_sure(
    monkeypatch: pytest.MonkeyPatch, here: dict[int, float], digit: int, sure: float
) -> None:
    """Test that a digit is only sure when no other one is likely."""
    box = np.array([[100, 50, 40, 64]], dtype=np.float32)

    def read(_: Picture, boxes: Floats) -> Floats:
        shown = np.zeros((*boxes.shape[:-1], 11), dtype=np.float32)
        higher = boxes[..., 1] < box[0, 1]
        shown[higher, 9] = 0.95
        for likely, value in here.items():
            shown[~higher, likely] = value
        return shown

    recognizer = get_recognizer()
    monkeypatch.setattr(recognizer, "read", read)
    assert recognizer.read_steady(load("gas_dark"), box) == (digit, pytest.approx(sure))


def test_later_photo() -> None:
    """Test a gas photo taken months later in different lighting."""
    reading = reader_for("gas_turning_2").read(photo("gas_dark"))
    assert reading.text.startswith("248.27")
    assert reading.confidence > 0.9


def test_incomplete_picture() -> None:
    """Test that a JPEG with missing data is rejected, but not one with extra data."""
    whole, progressive = photo("water_upright"), io.BytesIO()
    for broken in (whole[:20000], whole[:20000] + whole[20500:]):
        with pytest.raises(ValueError, match="complete"):
            decode(broken)
    assert decode(whole + b"\0SEFT").shape == (600, 800, 3)
    Image.new("RGB", (80, 60)).save(progressive, "JPEG", progressive=True)
    assert decode(progressive.getvalue()).shape == (60, 80, 3)


def test_photo_stored_sideways() -> None:
    """Test that a phone photo is turned the way a browser shows it."""
    exif, stored = Image.Exif(), io.BytesIO()
    exif[ExifTags.Base.Orientation] = 6
    Image.new("RGB", (80, 60)).save(stored, "JPEG", exif=exif)
    assert decode(stored.getvalue()).shape == (80, 60, 3)


class Meter(ReadingFilter):
    """Filter helper advancing 10 minutes per reading."""

    def __init__(self, decimals: int = 3) -> None:
        """Initialize the filter."""
        super().__init__(
            min_confidence=0.85, max_increase_per_hour=5, decimals=decimals
        )
        self.now = datetime(2026, 12, 1, tzinfo=UTC)

    def read(
        self,
        value: float,
        *,
        unclear: int | tuple[int, ...] = (),
        between: int | None = None,
        alignment: float = 1,
    ) -> tuple[str, float | None]:
        """Evaluate one synthetic reading."""
        self.now += timedelta(minutes=10)
        digits = f"{round(value * 10**self._decimals):08}"
        if between is not None:
            digits = f"{digits[:between]}x{digits[between + 1 :]}"
        unclear = unclear if isinstance(unclear, tuple) else (unclear,)
        confidences = [0.6 if wheel in unclear else 1.0 for wheel in range(8)]
        if between is not None:
            confidences[between] = 0.2
        reading = Reading(
            digits=digits,
            text="",
            value=value if between is None else None,
            confidences=confidences,
            confidence=min(confidences),
            alignment=alignment,
            picture=b"",
            wheel=np.zeros((60, 16), dtype=np.uint8),
        )
        return self.evaluate(reading, self.now), self.value


def test_filter() -> None:
    """Test valid, unchanged, and rejected readings."""
    evaluate = Meter().read

    assert evaluate(100.005) == ("accepted", 100.005)
    assert evaluate(100.005) == ("accepted", 100.005)  # unchanged valid reading
    assert evaluate(100.000) == ("accepted", 100.005)  # turning last wheel slack
    assert evaluate(100.5) == ("accepted", 100.5)
    assert evaluate(100.61, between=5, unclear=6) == ("indeterminate_digit", 100.5)
    assert evaluate(100.6, alignment=0.1) == ("rejected_alignment", 100.5)
    assert evaluate(170) == ("rejected_jump", 100.5)
    assert evaluate(100.6) == ("accepted", 100.6)


@pytest.mark.parametrize(
    ("state", "reason"),
    [("unclear", "rejected_low_confidence"), ("between", "indeterminate_digit")],
)
def test_filter_stopped_wheel(state: str, reason: str) -> None:
    """Test that an unclear digit can confirm the total, but never changes it."""
    evaluate = Meter().read
    assert evaluate(966.799) == ("accepted", 966.799)
    # The meter stopped while its wheels turn
    assert evaluate(966.800, **{state: 5}) == ("accepted", 966.799)
    assert evaluate(966.800) == ("accepted", 966.8)
    # Something was used, but it is not clear how much
    assert evaluate(966.913, **{state: 5}) == (reason, 966.8)
    assert evaluate(965.900, **{state: 5}) == (reason, 966.8)
    assert evaluate(966.913) == ("accepted", 966.913)


def test_filter_unclear_digit_that_did_not_change() -> None:
    """Test that dirt on the first digits does not stop the readings."""
    evaluate = Meter().read
    assert evaluate(966.758) == ("accepted", 966.758)
    assert evaluate(967.913, unclear=(0, 1, 3)) == ("accepted", 967.913)
    # After a digit that changed, the same digit can also be a wrong one
    assert evaluate(968.923, unclear=5) == ("rejected_low_confidence", 967.913)


def test_filter_unclear_wheel_at_the_start() -> None:
    """Test that the first total has no unclear digit."""
    assert Meter().read(966.758, unclear=6) == ("rejected_low_confidence", None)


def test_filter_never_accepts_repeated_implausible() -> None:
    """Test that repeated implausible or low-confidence readings are never accepted."""
    evaluate = Meter().read
    assert evaluate(100.55) == ("accepted", 100.55)
    for _ in range(5):
        assert evaluate(100.71, unclear=(5, 6)) == ("rejected_low_confidence", 100.55)
    # Repeated regression or jump must never be silently accepted
    for _ in range(5):
        assert evaluate(0.2) == ("rejected_regression", 100.55)
    for _ in range(5):
        assert evaluate(900.0) == ("rejected_jump", 100.55)


def test_filter_impossible_jump_stays_rejected() -> None:
    """Test that waiting helps the right reading, but not a wrong one."""
    evaluate = Meter().read
    assert evaluate(100.5) == ("accepted", 100.5)
    for _ in range(24 * 3):
        assert evaluate(110.509) == ("rejected_jump", 100.5)
        assert evaluate(110.5) == ("rejected_jump", 100.5)  # last wheel turning
    assert evaluate(105.5) == ("accepted", 105.5)


def test_filter_without_decimals() -> None:
    """Test that a few steps of a coarse last wheel are not a jump."""
    evaluate = Meter(decimals=0).read
    assert evaluate(120) == ("accepted", 120)  # the last wheel was turning
    assert evaluate(128) == ("accepted", 128)
    assert evaluate(228) == ("rejected_jump", 128)


def test_filter_confirmed_by_hand() -> None:
    """Test that an explicitly confirmed calibration total updates the baseline."""
    meter = Meter()
    meter.set(955.629)
    meter.confirm(955.62, meter.now)  # last wheel turning
    assert meter.value == 955.629
    meter.confirm(955.622, meter.now)
    assert meter.value == 955.622
    meter.confirm(855.62, meter.now)
    assert meter.value == 855.62
    # Also when the first good reading comes days later
    meter.now += timedelta(days=2)
    assert meter.read(895.62) == ("accepted", 895.62)


def last_wheels(name: str) -> list[Picture]:
    """Return pictures of a last wheel, taken every 10 minutes."""
    strip = decode(photo(name))[..., 0]
    return np.split(strip, strip.shape[1] // 16, axis=1)


def test_leak_on_photos() -> None:
    """Test a real leak of about 10 liters a day, with and without a pause."""
    drip, still = last_wheels("wheel_dripping"), last_wheels("wheel_still")
    for wheels, found in ((drip, [145, 146]), (drip[:70] + still + drip[70:], [])):
        leak = Leak()
        answers = [leak.update(w, 0, 1, 1e9 + n * 600) for n, w in enumerate(wheels)]
        assert [n for n, answer in enumerate(answers) if answer] == found


@pytest.mark.parametrize(
    ("usual", "liters", "every", "digit", "minutes"),
    [
        pytest.param(75, 250, 10, 1, 20, id="burst pipe, small home"),
        pytest.param(340, 250, 10, 1, 50, id="burst pipe, family"),
        pytest.param(75, 250, 10, 1000, 120, id="burst pipe, meter without liters"),
        pytest.param(75, 5, 45, 1, 1450, id="toilet, small home"),
        pytest.param(340, 5, 45, 1, 2890, id="toilet, family"),
        pytest.param(75, 5, 70, 1, None, id="with pauses"),
    ],
)
def test_leak(
    usual: float, liters: float, every: int, digit: float, minutes: int | None
) -> None:
    """Test how long it takes to find a leak, for a home with this use per day."""
    wheels, leak = last_wheels("wheel_dripping")[::40], Leak(usual=usual, days=30)
    for time in range(0, 5000, 10):
        times = time // every
        total = times * liters // digit * digit
        if leak.update(wheels[times % 2], total, digit, 1e9 + time * 60):
            assert time == minutes
            return
    assert minutes is None


def test_leak_starts_again() -> None:
    """Test readings that say nothing about the use of water."""
    leak, wheel = Leak(usual=75, days=30), np.eye(60, 16, dtype=np.uint8)
    for minutes, total, answer in (
        (0, 955000, None),
        (10, 955000, False),
        (20, 155000, None),  # Corrected in the dialog
        (30, 955000, None),
        (40, 955000, False),
        (100, 955200, False),  # Photos are missing now and then
        (170, 955600, None),  # Nobody knows if the water stopped
        (180, 955600, False),
        (190, 956000, True),  # A printed 0 looks always the same
        (40, 956000, None),  # The clock was set back
    ):
        assert leak.update(wheel, total, 1, 1e9 + minutes * 60) is answer
    assert leak.usual < 100
