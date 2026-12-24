"""Button for the Automatic Meter Reader integration."""

from typing import override

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import AutomaticMeterReaderConfigEntry
from .entity import MeterEntity

# The camera takes one picture at a time
PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AutomaticMeterReaderConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the button of a meter."""
    async_add_entities([MeterReadButton(entry.runtime_data, "read_now")])


class MeterReadButton(MeterEntity, ButtonEntity):
    """Button that reads the meter now."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    @override
    def available(self) -> bool:
        """Stay usable after a failed reading, so that it can be tried again."""
        return True

    @override
    async def async_press(self) -> None:
        """Read the meter now."""
        await self.coordinator.async_read_now()
