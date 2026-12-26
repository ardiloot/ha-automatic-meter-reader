"""Diagnostics for the Automatic Meter Reader integration."""

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from .coordinator import AutomaticMeterReaderConfigEntry

# A meter often has a serial number or an address next to the counter
TO_REDACT = {"picture", "wheel"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: AutomaticMeterReaderConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a meter."""
    coordinator = entry.runtime_data
    reading = coordinator.data_or_none
    return {
        "data": dict(entry.data),
        "options": dict(entry.options),
        "calibration": async_redact_data(asdict(coordinator.calibration), TO_REDACT),
        "last_reading": (
            {
                **async_redact_data(asdict(reading), TO_REDACT),
                "taken_at": coordinator.taken_at.isoformat(),
            }
            if reading and coordinator.taken_at
            else None
        ),
    }
