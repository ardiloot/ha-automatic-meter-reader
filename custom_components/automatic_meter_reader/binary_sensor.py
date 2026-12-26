"""Binary sensor for the Automatic Meter Reader integration."""

from contextlib import suppress
from dataclasses import asdict, replace
from datetime import datetime
from typing import override

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import CONF_UNIT_OF_MEASUREMENT, UnitOfVolume
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoredExtraData, RestoreEntity
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import VolumeConverter

from .const import CONF_METER_TYPE, DOMAIN
from .coordinator import (
    AutomaticMeterReaderConfigEntry,
    AutomaticMeterReaderCoordinator,
)
from .engine.leak import GAP, INTERVAL, Leak
from .entity import MeterEntity

# The coordinator reads the meter, so updates need no limit
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AutomaticMeterReaderConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the leak sensor of a water meter."""
    interval = entry.runtime_data.update_interval
    often = interval is None or interval.total_seconds() <= INTERVAL
    if entry.data[CONF_METER_TYPE] == "water" and often:
        async_add_entities([MeterLeakSensor(entry.runtime_data)])
    elif leak := er.async_get(hass).async_get_entity_id(
        "binary_sensor", DOMAIN, f"{entry.entry_id}_leak"
    ):
        er.async_get(hass).async_remove(leak)  # The settings were different before


class MeterLeakSensor(MeterEntity, BinarySensorEntity, RestoreEntity):
    """Tells if water runs without a pause."""

    _attr_device_class = BinarySensorDeviceClass.MOISTURE
    _unrecorded_attributes = frozenset({"last_pause", "liters_since_pause"})

    def __init__(self, coordinator: AutomaticMeterReaderCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, "leak")
        self._leak = Leak()

    @property
    @override
    def extra_restore_state_data(self) -> RestoredExtraData:
        """Keep everything but the picture for the next start."""
        return RestoredExtraData(asdict(replace(self._leak, wheel=None)))

    @override
    async def async_added_to_hass(self) -> None:
        """Continue from the last start."""
        await super().async_added_to_hass()
        if last := await self.async_get_last_extra_data():
            with suppress(TypeError):  # From something else with the same name
                self._leak = Leak(**last.as_dict())
        if self.coordinator.confirmed_total is not None:
            self._leak.time = 0  # A total that was corrected is no use of water
        self.coordinator.on_total = self._handle_total

    @callback
    def _handle_total(self, total: float, taken_at: datetime) -> None:
        """Handle a good reading."""
        coordinator, leak = self.coordinator, self._leak
        liters = VolumeConverter.converter_factory(
            coordinator.config_entry.data[CONF_UNIT_OF_MEASUREMENT], UnitOfVolume.LITERS
        )
        digit = 10**-coordinator.calibration.decimals
        self._attr_is_on = leak.update(
            coordinator.data.wheel, liters(total), liters(digit), taken_at.timestamp()
        )
        self._attr_extra_state_attributes = {
            "last_pause": dt_util.utc_from_timestamp(leak.pause).isoformat(),
            "liters_since_pause": round(leak.total - leak.start),
        }
        self.async_write_ha_state()

    @callback
    @override
    def _handle_coordinator_update(self) -> None:
        """Forget the last answer when no reading was good for a while."""
        if dt_util.utcnow().timestamp() - self._leak.time > GAP:
            self._attr_is_on = None
        super()._handle_coordinator_update()
