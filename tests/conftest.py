"""Fixtures for the tests."""

from collections.abc import AsyncGenerator
import os
from pathlib import Path
from typing import Any

import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    mock_component,
    mock_restore_cache_with_extra_data,
)

# Tests that run in parallel would fight over the processor. This has to be set before
# the integration below imports NumPy.
os.environ["OPENBLAS_NUM_THREADS"] = "1"

from custom_components.automatic_meter_reader.const import DOMAIN
from custom_components.automatic_meter_reader.engine.detect import detect_register
from custom_components.automatic_meter_reader.engine.picture import decode, straighten
from custom_components.automatic_meter_reader.engine.reader import Calibration
from custom_components.automatic_meter_reader.engine.recognizer import get_recognizer
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util

PHOTOS = Path(__file__).parent / "photos"


def photo(name: str) -> bytes:
    """Return a photo of a meter."""
    return (PHOTOS / f"{name}.jpg").read_bytes()


class MeterCamera:
    """A camera on a device that sends the photo you give it."""

    def __init__(self, entity_id: str, device_id: str, file: Path) -> None:
        """Initialize the camera."""
        self.entity_id, self.device_id, self._file = entity_id, device_id, file

    def show(self, picture: bytes) -> None:
        """Send this from now on."""
        self._file.write_bytes(picture)

    def unplug(self) -> None:
        """Stop sending pictures."""
        self._file.unlink()


async def restart(hass: HomeAssistant, meter: MockConfigEntry, total: float) -> None:
    """Start a meter again that had this total before."""
    assert await hass.config_entries.async_unload(meter.entry_id)
    last = {
        "native_value": total,
        "native_unit_of_measurement": "m³",
        "last_valid_reading": dt_util.utcnow().isoformat(),
    }
    state = State("sensor.water_meter_total", str(total))
    mock_restore_cache_with_extra_data(hass, [(state, last)])
    assert await hass.config_entries.async_setup(meter.entry_id)
    await hass.async_block_till_done()


@pytest.fixture(autouse=True)
async def setup_ha(
    hass: HomeAssistant, enable_custom_integrations: None, tmp_path: Path
) -> None:
    """Allow custom integrations, and do without the files of the frontend."""
    mock_component(hass, "frontend")
    hass.config.config_dir = str(tmp_path)


@pytest.fixture
async def camera(hass: HomeAssistant, tmp_path: Path) -> AsyncGenerator[MeterCamera]:
    """Return a camera that looks at a water meter."""
    file = tmp_path / "camera.jpg"
    file.write_bytes(photo("water_upright"))
    entry = MockConfigEntry(
        domain="local_file", title="Meter camera", options={"file_path": str(file)}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("test", "camera")}
    )
    er.async_get(hass).async_update_entity("camera.meter_camera", device_id=device.id)
    yield MeterCamera("camera.meter_camera", device.id, file)


@pytest.fixture(scope="session")
def calibration() -> dict[str, Any]:
    """Return the calibration for the photo of the upright water meter."""
    raw = photo("water_upright")
    flat = straighten(decode(raw), True)
    corners = detect_register(get_recognizer(), flat, 8)
    assert corners is not None
    return Calibration(
        picture=raw,
        wide_angle=True,
        rot90=0,
        fine_deg=0,
        crop=(0.0, 0.0, 1.0, 1.0),
        corners=corners,
        digits=8,
        decimals=3,
    ).as_dict()


@pytest.fixture
async def meter(
    hass: HomeAssistant, camera: MeterCamera, calibration: dict[str, Any]
) -> MockConfigEntry:
    """Return a water meter that was added with the dialog."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Water meter",
        data={
            "camera": camera.entity_id,
            "meter_type": "water",
            "unit_of_measurement": "m³",
            "calibration": calibration,
        },
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry
