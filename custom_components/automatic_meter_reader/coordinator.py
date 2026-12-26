"""Coordinator that takes a picture of a meter and reads it."""

from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import override

from homeassistant.components.camera import async_get_image
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
    UpdateFailedUnreachable,
)
from homeassistant.util import dt as dt_util, slugify

from .archive import save_photo
from .const import (
    CAPTURE_TIMEOUT,
    CONF_CAMERA,
    CONF_MIN_CONFIDENCE,
    CONF_SAVE_PHOTOS,
    DEFAULT_MIN_CONFIDENCE,
    DOMAIN,
    LOGGER,
    RETRY_AFTER,
    update_interval_minutes,
)
from .engine.reader import Calibration, Reader, Reading

type AutomaticMeterReaderConfigEntry = ConfigEntry[AutomaticMeterReaderCoordinator]


class AutomaticMeterReaderCoordinator(DataUpdateCoordinator[Reading]):
    """Take a picture of one meter and read it."""

    config_entry: AutomaticMeterReaderConfigEntry
    taken_at: datetime | None = None
    new_photo = True
    # The total tells the leak sensor about every good reading
    on_total: Callable[[float, datetime], None] | None = None
    _last_photo: bytes | None = None

    def __init__(
        self,
        hass: HomeAssistant,
        entry: AutomaticMeterReaderConfigEntry,
        calibration: Calibration,
        confirmed_total: float | None,
    ) -> None:
        """Initialize the coordinator."""
        minutes = update_interval_minutes(entry.data, entry.options)
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=entry.title,
            update_interval=timedelta(minutes=minutes) if minutes > 0 else None,
        )
        self.calibration = calibration
        self.confirmed_total = confirmed_total
        self.min_confidence: float = (
            entry.options.get(CONF_MIN_CONFIDENCE, DEFAULT_MIN_CONFIDENCE) / 100
        )
        self._reader = Reader(calibration, self.min_confidence)
        self._photos: Path | None = None
        if entry.options.get(CONF_SAVE_PHOTOS):
            # Not in the configuration folder, that is a part of every backup
            media = next(iter(hass.config.media_dirs.values()))
            self._photos = Path(media, DOMAIN, slugify(entry.title))

    @override
    async def _async_update_data(self) -> Reading:
        """Take a picture and read it."""
        camera = self.config_entry.data[CONF_CAMERA]
        retry_after = RETRY_AFTER if self.update_interval is not None else None
        try:
            image = await async_get_image(self.hass, camera, CAPTURE_TIMEOUT)
        except HomeAssistantError as err:
            raise UpdateFailedUnreachable(
                translation_domain=DOMAIN,
                translation_key="camera_failed",
                translation_placeholders={"camera": camera, "error": str(err)},
                retry_after=retry_after,
            ) from err
        taken_at = dt_util.utcnow()
        # Some cameras repeat their last photo while they are offline
        self.new_photo = image.content != self._last_photo
        self._last_photo = image.content
        if not self.new_photo and self.taken_at:
            taken_at = self.taken_at
        local_time = dt_util.as_local(taken_at)
        if self._photos and self.new_photo:
            try:
                await self.hass.async_add_executor_job(
                    save_photo, self._photos, image.content, local_time
                )
            except OSError as err:
                # The meter can still be read, for example with a full disk
                LOGGER.warning("%s: photo not saved: %s", self.name, err)
        try:
            reading = await self.hass.async_add_executor_job(
                self._reader.read, image.content, f"{local_time:%Y-%m-%d %H:%M:%S}"
            )
        except (OSError, ValueError) as err:
            if self.last_update_success and self.data_or_none:
                # A photo is damaged now and then, that is not an outage
                self.new_photo = False
                return self.data
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="reading_failed",
                translation_placeholders={"error": str(err)},
                retry_after=retry_after,
            ) from err
        self.taken_at = taken_at
        return reading

    async def async_read_now(self) -> None:
        """Read the meter now, and raise if that fails."""
        await self.async_refresh()
        if not self.last_update_success:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="read_now_failed",
                translation_placeholders={"error": str(self.last_exception)},
            ) from self.last_exception
