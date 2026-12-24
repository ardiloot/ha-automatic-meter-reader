"""Image for the Automatic Meter Reader integration."""

from typing import override

from homeassistant.components.image import ImageEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import (
    AutomaticMeterReaderConfigEntry,
    AutomaticMeterReaderCoordinator,
)
from .entity import MeterEntity

# The coordinator takes the picture, so updates need no limit
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AutomaticMeterReaderConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the image of a meter."""
    async_add_entities([MeterPicture(entry.runtime_data)])


class MeterPicture(MeterEntity, ImageEntity):
    """The last picture, with the digits that were read."""

    _attr_content_type = "image/jpeg"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: AutomaticMeterReaderCoordinator) -> None:
        """Initialize the image."""
        MeterEntity.__init__(self, coordinator, "picture")
        ImageEntity.__init__(self, coordinator.hass)
        self._attr_image_last_updated = coordinator.taken_at

    @callback
    @override
    def _handle_coordinator_update(self) -> None:
        """Handle a new picture."""
        self._attr_image_last_updated = self.coordinator.taken_at
        super()._handle_coordinator_update()

    @override
    async def async_image(self) -> bytes | None:
        """Return the picture."""
        reading = self.coordinator.data_or_none
        return reading.picture if reading else None
