"""Storage for the calibration of each meter."""

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN
from .engine.reader import Calibration


def calibration_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    """Return the storage of a meter."""
    return Store(hass, 1, f"{DOMAIN}.{entry_id}")


async def async_load_calibration(
    hass: HomeAssistant, entry_id: str
) -> Calibration | None:
    """Return the calibration of a meter."""
    data = await calibration_store(hass, entry_id).async_load()
    return Calibration.from_dict(data) if data else None
