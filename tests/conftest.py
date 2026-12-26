"""Fixtures for the tests."""

from collections.abc import AsyncGenerator, Mapping
from functools import cache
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

from meters import METERS, photo

from custom_components.automatic_meter_reader import coordinator
from custom_components.automatic_meter_reader.const import DOMAIN, METER_TYPES
from custom_components.automatic_meter_reader.engine.reader import (
    Calibration,
    Reader,
    Reading,
)
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util


@cache
def read_once(calibration: Calibration, readable: float, data: bytes) -> Reading:
    """Save time, because most of these tests show the same photos."""
    return Reader(calibration, readable).read(data)


class ReaderWithMemory(Reader):
    """A reader that reads every photo only once."""

    def read(self, data: bytes, stamp: str = "") -> Reading:
        """Return the reading for a photo, without the time."""
        return read_once(self._calibration, self._readable, data)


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


async def restart(
    hass: HomeAssistant,
    meter: MockConfigEntry,
    total: float,
    leak: Mapping[str, Any] | None = None,
) -> None:
    """Start a meter again that had this total before, and this about leaks."""
    assert await hass.config_entries.async_unload(meter.entry_id)
    last = {
        "native_value": total,
        "native_unit_of_measurement": "m³",
        "last_valid_reading": dt_util.utcnow().isoformat(),
    }
    states = [(State("sensor.water_meter_total", str(total)), last)]
    if leak:
        states.append((State("binary_sensor.water_meter_leak", "off"), dict(leak)))
    mock_restore_cache_with_extra_data(hass, states)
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
async def camera(
    hass: HomeAssistant, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncGenerator[MeterCamera]:
    """Return a camera that looks at a water meter."""
    monkeypatch.setattr(coordinator, "Reader", ReaderWithMemory)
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


async def add_meter(
    hass: HomeAssistant, camera: MeterCamera, name: str, meter_type: str
) -> MockConfigEntry:
    """Return a real meter that was added with the dialog."""
    camera.show(photo(METERS[name].photo))
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=METER_TYPES[meter_type].name,
        data={
            "camera": camera.entity_id,
            "meter_type": meter_type,
            "unit_of_measurement": METER_TYPES[meter_type].units[0],
            "calibration": METERS[name].calibration.as_dict(),
        },
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


@pytest.fixture
async def meter(hass: HomeAssistant, camera: MeterCamera) -> MockConfigEntry:
    """Return a water meter."""
    return await add_meter(hass, camera, "water_upright", "water")
