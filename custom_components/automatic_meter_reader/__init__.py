"""Read water, gas, and electricity meters with a camera."""

from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryError
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.event import async_track_entity_registry_updated_event
from homeassistant.helpers.typing import ConfigType

from .const import CONF_CALIBRATION, CONF_CAMERA, CONF_TOTAL, DOMAIN, PLATFORMS
from .coordinator import (
    AutomaticMeterReaderConfigEntry,
    AutomaticMeterReaderCoordinator,
)
from .panel import async_setup_panel
from .store import async_load_calibration, calibration_store

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up what all meters share."""
    await async_setup_panel(hass)
    return True


async def async_setup_entry(
    hass: HomeAssistant, entry: AutomaticMeterReaderConfigEntry
) -> None:
    """Set up a meter."""
    confirmed_total = entry.data.get(CONF_TOTAL)
    if new := entry.data.get(CONF_CALIBRATION):
        await calibration_store(hass, entry.entry_id).async_save(new)
    calibration = await async_load_calibration(hass, entry.entry_id)
    if calibration is None:
        raise ConfigEntryError(
            translation_domain=DOMAIN, translation_key="not_calibrated"
        )

    coordinator = AutomaticMeterReaderCoordinator(
        hass, entry, calibration, confirmed_total
    )
    on_demand = coordinator.update_interval is None or entry.pref_disable_polling
    if confirmed_total is not None or not on_demand:
        # Restore the unread deadline even if the camera is offline at startup.
        await coordinator.async_refresh()
    entry.runtime_data = coordinator
    # Strip transient setup fields from the current entry data after first refresh
    if CONF_CALIBRATION in entry.data or CONF_TOTAL in entry.data:
        cleaned = {
            k: v
            for k, v in entry.data.items()
            if k not in (CONF_CALIBRATION, CONF_TOTAL)
        }
        hass.config_entries.async_update_entry(entry, data=cleaned)
    # Also when the meter is renamed, its device has the same name
    entry.async_on_unload(entry.add_update_listener(_async_reload))

    @callback
    def _follow_camera(event: Event[er.EventEntityRegistryUpdatedData]) -> None:
        if event.data["action"] == "update" and "entity_id" in event.data["changes"]:
            hass.config_entries.async_update_entry(
                entry, data={**entry.data, CONF_CAMERA: event.data["entity_id"]}
            )

    entry.async_on_unload(
        async_track_entity_registry_updated_event(
            hass, entry.data[CONF_CAMERA], _follow_camera
        )
    )
    # The leak sensor first, so that it hears about every reading
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS[:1])
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS[1:])


async def _async_reload(
    hass: HomeAssistant, entry: AutomaticMeterReaderConfigEntry
) -> None:
    """Start again after something about the meter changed."""
    hass.config_entries.async_schedule_reload(entry.entry_id)


async def async_unload_entry(
    hass: HomeAssistant, entry: AutomaticMeterReaderConfigEntry
) -> None:
    """Unload a meter."""
    await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)


async def async_remove_entry(
    hass: HomeAssistant, entry: AutomaticMeterReaderConfigEntry
) -> None:
    """Delete the calibration of a removed meter."""
    await calibration_store(hass, entry.entry_id).async_remove()
