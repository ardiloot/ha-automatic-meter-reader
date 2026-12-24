"""Base entity for the Automatic Meter Reader integration."""

from homeassistant.helpers.device import async_entity_id_to_device
from homeassistant.helpers.device_registry import ChildDeviceEntry, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_CAMERA, CONF_METER_TYPE, DOMAIN, METER_TYPES
from .coordinator import AutomaticMeterReaderCoordinator


class MeterEntity(CoordinatorEntity[AutomaticMeterReaderCoordinator]):
    """An entity of a meter."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: AutomaticMeterReaderCoordinator, key: str) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_translation_key = key
        camera = async_entity_id_to_device(coordinator.hass, entry.data[CONF_CAMERA])
        via_device_id = camera.id if camera else None
        if isinstance(camera, ChildDeviceEntry):
            # Home Assistant refuses a link to a part of a device
            via_device_id = camera.parent_device_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            model=METER_TYPES[entry.data[CONF_METER_TYPE]].name,
            via_device_id=via_device_id,
        )
