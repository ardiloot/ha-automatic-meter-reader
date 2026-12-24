"""Active calibration session shared between the config flow and calibration page."""

import asyncio
from dataclasses import dataclass, field

from homeassistant.components.camera import async_get_image
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util.hass_dict import HassKey

from .const import CAPTURE_TIMEOUT, DOMAIN
from .engine.geometry import Corners, Crop
from .engine.picture import Picture, decode, encode, straighten
from .engine.reader import Calibration, Reading, read_register
from .engine.recognizer import READABLE


@dataclass(slots=True, kw_only=True)
class MeterSetup:
    """Snapshot and calibration state for one meter being set up or reconfigured."""

    camera: str
    meter_type: str
    unit: str
    digits: int
    decimals: int
    initial: Calibration | None = None
    calibration: Calibration | None = None
    reading: Reading | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    _preview: tuple[bool, Corners, int, int] | None = None
    photo: bytes = b""
    _raw: Picture | None = field(default=None, repr=False)
    _wide: Picture | None = field(default=None, repr=False)
    _wide_jpg: bytes = field(default=b"", repr=False)

    async def async_take_photo(self, hass: HomeAssistant) -> None:
        """Capture a fresh full-resolution snapshot from the camera."""
        try:
            image = await async_get_image(hass, self.camera, CAPTURE_TIMEOUT)
        except HomeAssistantError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="no_picture"
            ) from err
        self._raw = await hass.async_add_executor_job(decode, image.content)
        self.photo = image.content
        self._preview = None
        self._wide = None
        self._wide_jpg = b""

    def picture(self, wide_angle: bool) -> Picture:
        """Return the current snapshot as RGB, optionally lens-corrected."""
        if self._raw is None:
            self._raw = decode(self.photo)
        if not wide_angle:
            return self._raw
        if self._wide is None:
            self._wide = straighten(self._raw, True)
        return self._wide

    def photo_bytes(self, wide_angle: bool) -> bytes:
        """Return JPEG bytes for the current snapshot, optionally lens-corrected."""
        if not wide_angle:
            return self.photo
        if not self._wide_jpg:
            self._wide_jpg = encode(self.picture(True), quality=92)
        return self._wide_jpg

    def preview(
        self, wide_angle: bool, corners: Corners, digits: int, decimals: int
    ) -> Reading:
        """Keep only a clear preview of the current photo for confirmation."""
        self._preview = None
        reading = read_register(self.picture(wide_angle), corners, digits, decimals)
        if reading.value is not None and reading.confidence >= READABLE:
            self._preview = wide_angle, corners, digits, decimals
            self.reading = reading
        return reading

    def confirm(
        self,
        *,
        wide_angle: bool,
        rot90: int,
        fine_deg: float,
        crop: Crop,
        corners: Corners,
        digits: int,
        decimals: int,
    ) -> Reading:
        """Confirm the exact reading the user checked, without reading it again."""
        marks = wide_angle, corners, digits, decimals
        if self.reading is None or self._preview != marks:
            raise ValueError("Check the current reading before saving.")
        self.calibration = Calibration(
            picture=self.photo,
            wide_angle=wide_angle,
            rot90=rot90,
            fine_deg=fine_deg,
            crop=crop,
            corners=corners,
            digits=digits,
            decimals=decimals,
        )
        return self.reading


DATA_SETUPS: HassKey[dict[str, MeterSetup]] = HassKey(f"{DOMAIN}_setups")
