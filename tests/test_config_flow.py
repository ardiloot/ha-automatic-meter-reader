"""Tests for the native config flow and two-step calibration page API."""

import asyncio
from dataclasses import replace
from datetime import timedelta
from typing import Any
from unittest.mock import patch

from aiohttp.test_utils import TestClient
from conftest import MeterCamera, restart
from meters import METERS, photo
import numpy as np
from PIL import Image
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.typing import ClientSessionGenerator

from custom_components.automatic_meter_reader.const import DOMAIN
from custom_components.automatic_meter_reader.engine.picture import decode, encode
from custom_components.automatic_meter_reader.engine.reader import read_register
from custom_components.automatic_meter_reader.meter_setup import MeterSetup
from custom_components.automatic_meter_reader.panel import MeterSetupView
from custom_components.automatic_meter_reader.store import async_load_calibration
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    SOURCE_USER,
    ConfigEntryState,
    ConfigFlowResult,
)
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, UnknownFlow
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_system import METRIC_SYSTEM, US_CUSTOMARY_SYSTEM

NO_METER = encode(np.full((600, 800, 3), 90, dtype=np.uint8))
UPRIGHT = METERS["water_upright"]
UPRIGHT_ROUGH = [[165, 152], [602, 156], [602, 214], [165, 210]]


async def start_to_calibrate(
    hass: HomeAssistant,
    camera: MeterCamera,
    meter_type: str = "water",
    unit: str = "m³",
) -> ConfigFlowResult:
    """Complete the native HA forms and reach the calibration external step."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    data_schema = result["data_schema"]
    assert data_schema is not None
    field = next(key for key in data_schema.schema if key == "camera")
    assert field.description == {"suggested_value": camera.entity_id}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"meter_type": meter_type, "camera": camera.entity_id}
    )
    assert result["step_id"] == "unit"
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], {"unit_of_measurement": unit}
    )


async def finish(
    hass: HomeAssistant, client: TestClient, flow_id: str, settings: dict[str, Any]
) -> ConfigFlowResult:
    """Check the reading for these marks, and save them."""
    url = f"/api/{DOMAIN}/{flow_id}"
    marks = {k: settings[k] for k in ("wide_angle", "corners", "digits", "decimals")}
    assert (await client.post(f"{url}/recognize", json=marks)).status == 200
    assert (await client.post(f"{url}/save", json=settings)).status == 200
    result = await hass.config_entries.flow.async_configure(flow_id)
    await hass.async_block_till_done()
    return result


async def test_add_meter(
    hass: HomeAssistant,
    camera: MeterCamera,
    hass_client: ClientSessionGenerator,
    hass_storage: dict[str, Any],
) -> None:
    """Test native setup + two-step calibration API saving a meter."""
    result = await start_to_calibrate(hass, camera)
    assert result["type"] is FlowResultType.EXTERNAL_STEP
    flow_id = result["flow_id"]
    assert result["url"].endswith(f"/automatic-meter-reader/{flow_id}")

    client = await hass_client()

    async def call(action: str, body: dict[str, Any] | None = None) -> tuple[int, Any]:
        resp = await client.post(f"/api/{DOMAIN}/{flow_id}/{action}", json=body or {})
        return resp.status, await resp.json()

    status, opened = await call("open")
    assert status == 200
    assert opened["unit"] == "m³"
    assert (opened["digits"], opened["decimals"]) == (8, 3)
    assert opened["initial"] is None
    assert opened["photo"]

    # Step 1: toggle wide-angle lens without recapturing
    status, img = await call("image", {"wide_angle": True})
    assert status == 200
    assert img["photo"]

    # Step 2: gentle snap + preview recognition + explicit save
    status, snapped = await call(
        "snap", {"wide_angle": True, "corners": UPRIGHT_ROUGH, "digits": 8}
    )
    assert status == 200
    assert snapped["snapped"]

    status, preview = await call(
        "recognize",
        {
            "wide_angle": True,
            "corners": snapped["corners"],
            "digits": 8,
            "decimals": 3,
        },
    )
    assert status == 200
    assert preview["text"] == "955.629"

    status, saved = await call(
        "save",
        {
            "wide_angle": True,
            "rot90": 0,
            "fine_deg": 0,
            "crop": [0, 0, 1, 1],
            "corners": snapped["corners"],
            "digits": 8,
            "decimals": 3,
        },
    )
    assert status == 200
    assert saved["saved"]

    # The page also finishes the flow, in case the dialog was closed
    result, late = await asyncio.gather(
        hass.config_entries.flow.async_configure(flow_id),
        hass.config_entries.flow.async_configure(flow_id, {}),
        return_exceptions=True,
    )
    assert isinstance(late, UnknownFlow)
    assert not isinstance(result, BaseException)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    [entry] = hass.config_entries.async_entries(DOMAIN)
    assert entry.title == "Water meter"
    assert entry.data == {
        "camera": camera.entity_id,
        "meter_type": "water",
        "unit_of_measurement": "m³",
        "update_interval": 10,
    }
    stored = hass_storage[f"{DOMAIN}.{entry.entry_id}"]["data"]
    assert stored["wide_angle"] is True
    assert stored["digits"] == 8
    assert stored["decimals"] == 3

    state = hass.states.get("sensor.water_meter_total")
    assert state is not None
    assert state.state == "955.629"
    assert state.attributes["device_class"] == "water"
    assert (await call("open"))[0] == 404


@pytest.mark.parametrize(
    ("name", "meter_type", "unit", "digits", "title", "device_class", "limit"),
    [
        ("gas_apator", "gas", "m³", (8, 3), "Gas meter", "gas", 10),
        ("water_badger", "water", "CCF", (8, 3), "Water meter", "water", 1.77),
        (
            "electricity_pafal",
            "electricity",
            "kWh",
            (7, 1),
            "Electricity meter",
            "energy",
            50,
        ),
    ],
)
async def test_meter_types(
    hass: HomeAssistant,
    camera: MeterCamera,
    hass_client: ClientSessionGenerator,
    name: str,
    meter_type: str,
    unit: str,
    digits: tuple[int, int],
    title: str,
    device_class: str,
    limit: float,
) -> None:
    """Test adding other kinds of meters, from the first form to the total."""
    hass.config.units = US_CUSTOMARY_SYSTEM if unit == "CCF" else METRIC_SYSTEM
    meter = METERS[name]
    camera.show(photo(meter.photo))
    flow_id = (await start_to_calibrate(hass, camera, meter_type, unit))["flow_id"]
    client = await hass_client()
    opened = await (await client.post(f"/api/{DOMAIN}/{flow_id}/open")).json()
    assert opened["unit"] == unit
    assert (opened["digits"], opened["decimals"]) == digits

    entry = (await finish(hass, client, flow_id, meter.settings))["result"]
    assert entry.title == title
    [total] = hass.states.async_all("sensor")
    # The last wheel can be turning
    assert float(total.state) == pytest.approx(
        float(meter.reading), abs=10 ** (1 - meter.decimals)
    )
    assert total.attributes["unit_of_measurement"] == unit
    assert total.attributes["device_class"] == device_class
    assert total.attributes["state_class"] == "total_increasing"

    options = await hass.config_entries.options.async_init(entry.entry_id)
    data_schema = options["data_schema"]
    assert data_schema is not None
    assert data_schema({})["max_increase_per_hour"] == limit


async def test_no_camera_and_offline_camera(
    hass: HomeAssistant, camera: MeterCamera
) -> None:
    """Test error handling when camera is unreachable or no cameras exist."""
    camera.unplug()
    result = await start_to_calibrate(hass, camera)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "unit"
    assert result["errors"] == {"base": "cannot_connect"}

    hass.states.async_remove(camera.entity_id)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_camera"


async def test_save_requires_current_preview(
    hass: HomeAssistant,
    camera: MeterCamera,
    hass_client: ClientSessionGenerator,
) -> None:
    """Reject unpreviewed edits, stale photos and unreadable replacements."""
    result = await start_to_calibrate(hass, camera)
    client = await hass_client()
    url = f"/api/{DOMAIN}/{result['flow_id']}"
    marks, settings = UPRIGHT.marks, UPRIGHT.settings

    assert (await client.post(f"{url}/save", json=settings)).status == 400
    assert (await client.post(f"{url}/recognize", json=marks)).status == 200
    for change in (
        {"corners": UPRIGHT_ROUGH},
        {"digits": 7},
        {"decimals": 2},
        {"wide_angle": False},
    ):
        assert (await client.post(f"{url}/save", json=settings | change)).status == 400

    assert (await client.post(f"{url}/image", json={"wide_angle": False})).status == 200
    assert (await client.post(f"{url}/save", json=settings)).status == 400
    assert (await client.post(f"{url}/recognize", json=marks)).status == 200
    invalid = {**marks, "corners": [[9999, 0]] * 4}
    assert (await client.post(f"{url}/recognize", json=invalid)).status == 400
    assert (await client.post(f"{url}/save", json=settings)).status == 400
    assert (await client.post(f"{url}/recognize", json=marks)).status == 200

    camera.show(NO_METER)
    assert (await client.post(f"{url}/retake", json={})).status == 200
    assert (await client.post(f"{url}/save", json=settings)).status == 400
    reading = await (await client.post(f"{url}/recognize", json=marks)).json()
    assert reading["min_confidence"] < reading["readable_threshold"]
    assert (await client.post(f"{url}/save", json=settings)).status == 400
    # Also when there is a number, but one of its digits is only a guess
    clear = read_register(decode(UPRIGHT.calibration.picture), UPRIGHT.corners, 8, 3)
    unclear = replace(clear, value=955.629, confidence=0.84)
    with patch(f"{MeterSetup.__module__}.read_register", return_value=unclear):
        assert (await client.post(f"{url}/recognize", json=marks)).status == 200
    assert (await client.post(f"{url}/save", json=settings)).status == 400
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.EXTERNAL_STEP
    assert not hass.config_entries.async_entries(DOMAIN)
    hass.config_entries.flow.async_abort(result["flow_id"])


async def test_two_rates_on_one_camera(
    hass: HomeAssistant, camera: MeterCamera, hass_client: ClientSessionGenerator
) -> None:
    """Test an electricity meter with a row of digits for the night and the day."""
    client = await hass_client()
    camera.show(photo("electricity_landis_gyr"))
    for name, title in (
        ("electricity_low", "Electricity meter"),
        ("electricity_normal", "Electricity meter 2"),
    ):
        result = await start_to_calibrate(hass, camera, "electricity", "kWh")
        result = await finish(hass, client, result["flow_id"], METERS[name].settings)
        assert result["title"] == title

    # Also when the camera moved, the rows are not mixed up
    moved = Image.fromarray(decode(photo("electricity_landis_gyr")))
    camera.show(encode(np.asarray(moved.rotate(3, translate=(20, 45)))))
    for number, total in (("", 76898), ("_2", 90312)):
        await hass.services.async_call(
            "button",
            "press",
            {"entity_id": f"button.electricity_meter{number}_read_now"},
            blocking=True,
        )
        state = hass.states.get(f"sensor.electricity_meter{number}_total")
        assert state is not None
        assert float(state.state) == total
        assert state.attributes["filter_status"] == "accepted"


async def test_calibration_api_retake_detect_and_validation(
    hass: HomeAssistant,
    camera: MeterCamera,
    hass_client: ClientSessionGenerator,
    hass_read_only_access_token: str,
) -> None:
    """Test retake, optional auto-detect, input validation, and admin auth."""
    camera.show(NO_METER)
    result = await start_to_calibrate(hass, camera)
    flow_id = result["flow_id"]

    ro_client = await hass_client(hass_read_only_access_token)
    assert (await ro_client.post(f"/api/{DOMAIN}/{flow_id}/open")).status == 401

    client = await hass_client()

    async def call(action: str, body: dict[str, Any] | None = None) -> tuple[int, Any]:
        resp = await client.post(f"/api/{DOMAIN}/{flow_id}/{action}", json=body or {})
        return resp.status, await resp.json()

    # Retake after camera fails vs recovers
    camera.unplug()
    assert (await call("retake", {"wide_angle": True}))[0] == 400
    camera.show(photo("gas_dark"))
    status, retaken = await call("retake", {"wide_angle": True})
    assert status == 200
    assert retaken["photo"]

    # Auto-detect searches in the photo as it was prepared in the first step
    meter = METERS["gas_dark"]
    frame = {"rot90": 270, "fine_deg": 1.5, "crop": [0.1, 0.2, 0.8, 0.5]}
    with patch(
        f"{MeterSetupView.__module__}.detect_register",
        side_effect=[None, meter.corners],
    ) as detect:
        body = {"wide_angle": True, "digits": 8, **frame}
        assert await call("detect", body) == (200, {"found": False})
        status, found = await call("detect", body)
    assert status == 200
    assert found == {"found": True, "corners": [list(p) for p in meter.corners]}
    assert detect.call_args.args[2] == 8
    assert detect.call_args.kwargs == {**frame, "crop": (0.1, 0.2, 0.8, 0.5)}

    # Validation errors return 400
    base_marks = {
        "wide_angle": True,
        "corners": found["corners"],
        "digits": 8,
        "decimals": 3,
    }
    for bad in (
        {"corners": [[9000, 0], [9400, 0], [9400, 60], [9000, 60]]},
        {"corners": [[100, 100], [100, 100], [100, 100], [100, 100]]},
        {"digits": 5, "decimals": 5},
    ):
        assert (await call("recognize", base_marks | bad))[0] == 400

    status, preview = await call("recognize", base_marks)
    assert status == 200
    assert preview["value"] is not None

    base_save = {
        **base_marks,
        "rot90": 270,
        "fine_deg": 0,
        "crop": [0, 0, 1, 1],
    }
    for bad in (
        {"rot90": 45},
        {"fine_deg": 80},
        {"crop": [0.5, 0.5, 0.8, 0.8]},
        {"corners": [[9999, 0], [0, 0], [0, 0], [0, 0]]},
        {"corners": [[100, 100], [100, 100], [100, 100], [100, 100]]},
        {"digits": 5, "decimals": 5},
    ):
        assert (await call("save", base_save | bad))[0] == 400
    assert (await call("unknown_action"))[0] == 400
    assert (await call("save", base_save))[0] == 200


async def reconfigure(
    hass: HomeAssistant,
    meter: MockConfigEntry,
    camera: MeterCamera,
    meter_type: str,
    unit: str | None = None,
) -> str:
    """Complete the forms of an existing meter, and return the ID of the flow."""
    result = await meter.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"meter_type": meter_type, "camera": camera.entity_id}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"unit_of_measurement": unit} if unit else {}
    )
    assert result["type"] is FlowResultType.EXTERNAL_STEP
    return result["flow_id"]


async def test_reconfigure_preserves_until_saved(
    hass: HomeAssistant,
    camera: MeterCamera,
    meter: MockConfigEntry,
    hass_client: ClientSessionGenerator,
) -> None:
    """Test reconfigure loads existing settings and only saves on confirmation."""
    hass.config_entries.async_update_entry(meter, options={"max_increase_per_hour": 2})
    original = await async_load_calibration(hass, meter.entry_id)
    assert original is not None
    flow_id = await reconfigure(hass, meter, camera, "water", "gal")
    hass.config_entries.flow.async_abort(flow_id)
    assert await async_load_calibration(hass, meter.entry_id) == original
    assert meter.data["unit_of_measurement"] == "m³"

    flow_id = await reconfigure(hass, meter, camera, "water", "gal")
    client = await hass_client()
    opened = await (await client.post(f"/api/{DOMAIN}/{flow_id}/open")).json()
    assert opened["initial"]["digits"] == original.digits
    assert opened["initial"]["wide_angle"] is original.wide_angle
    changed = {"fine_deg": 1.3, "crop": [0.05, 0.05, 0.9, 0.9]}
    result = await finish(hass, client, flow_id, opened["initial"] | changed)
    assert result["reason"] == "reconfigure_successful"

    assert meter.data["unit_of_measurement"] == "gal"
    assert not meter.options  # unit changed, old unit limit cleared
    updated = await async_load_calibration(hass, meter.entry_id)
    assert updated is not None
    assert updated.fine_deg == 1.3
    assert updated.crop == (0.05, 0.05, 0.9, 0.9)
    state = hass.states.get("sensor.water_meter_total")
    assert state is not None
    assert float(state.state) == pytest.approx(3.617, abs=0.002)


@pytest.mark.parametrize(
    ("change", "meter_type", "unit"),
    [("camera", "electricity", "kWh"), ("resolution", "water", "m³")],
)
async def test_reconfigure_needs_new_marks(
    hass: HomeAssistant,
    camera: MeterCamera,
    meter: MockConfigEntry,
    hass_client: ClientSessionGenerator,
    change: str,
    meter_type: str,
    unit: str,
) -> None:
    """Test that old marks are not used for another camera or resolution."""
    if change == "camera":
        data = {**meter.data, "camera": "camera.old"}
        hass.config_entries.async_update_entry(meter, data=data)
    else:
        camera.show(encode(np.full((480, 640, 3), 90, dtype=np.uint8)))
    flow_id = await reconfigure(hass, meter, camera, meter_type)
    client = await hass_client()
    opened = await (await client.post(f"/api/{DOMAIN}/{flow_id}/open")).json()
    assert opened["initial"] is None
    assert opened["unit"] == unit
    hass.config_entries.flow.async_abort(flow_id)


async def test_repair_places_the_marks(
    hass: HomeAssistant,
    camera: MeterCamera,
    meter: MockConfigEntry,
    hass_client: ClientSessionGenerator,
) -> None:
    """Test that a repair moves the old marks, and goes on from the new number."""
    client = await hass_client()
    original = await async_load_calibration(hass, meter.entry_id)
    assert original is not None
    hass.config_entries.async_update_entry(
        meter,
        data={**meter.data, "update_interval": 10},
        options={"update_interval": 30, "max_increase_per_hour": 2},
    )
    await hass.async_block_till_done()
    await restart(hass, meter, 1200)

    async def reopen(picture: bytes) -> tuple[str, dict[str, Any]]:
        camera.show(picture)
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": SOURCE_RECONFIGURE, "entry_id": meter.entry_id},
            data=dict(meter.data),
        )
        assert result["type"] is FlowResultType.EXTERNAL_STEP
        flow_id = result["flow_id"]
        opened = await (await client.post(f"/api/{DOMAIN}/{flow_id}/open")).json()
        return flow_id, opened["initial"]

    flow_id, elsewhere = await reopen(photo("gas_dark"))
    assert elsewhere["corners"] is None
    assert elsewhere["crop"] == [0, 0, 1, 1]
    hass.config_entries.flow.async_abort(flow_id)

    lower = Image.fromarray(decode(photo("water_upright"))).rotate(0, translate=(0, 25))
    flow_id, moved = await reopen(encode(np.asarray(lower)))
    move = np.subtract(moved["corners"], original.corners).mean(axis=0)
    assert move == pytest.approx([0, 25], abs=3)
    await finish(hass, client, flow_id, moved)
    assert meter.data["update_interval"] == 30
    assert meter.options == {"max_increase_per_hour": 2}
    total = hass.states.get("sensor.water_meter_total")
    assert total is not None
    assert float(total.state) == pytest.approx(955.629, abs=0.01)


async def test_reconfigure_without_calibration(
    hass: HomeAssistant,
    camera: MeterCamera,
    meter: MockConfigEntry,
    hass_client: ClientSessionGenerator,
    hass_storage: dict[str, Any],
) -> None:
    """Test recovering a meter whose stored calibration was lost."""
    hass.config_entries.async_update_entry(meter, options={"max_increase_per_hour": 2})
    del hass_storage[f"{DOMAIN}.{meter.entry_id}"]
    await hass.config_entries.async_reload(meter.entry_id)
    assert meter.state is ConfigEntryState.SETUP_ERROR

    flow_id = await reconfigure(hass, meter, camera, "gas")
    done = await finish(hass, await hass_client(), flow_id, UPRIGHT.settings)
    assert done["reason"] == "reconfigure_successful"
    assert meter.state is ConfigEntryState.LOADED
    assert not meter.options  # the limit was for water


async def test_options(hass: HomeAssistant, meter: MockConfigEntry) -> None:
    """Test updating schedule and filter thresholds in options."""
    unclear = replace(
        meter.runtime_data.data, digits="00955777", value=955.777, confidences=[0.8] * 8
    )
    meter.runtime_data.async_set_updated_data(unclear)
    total = hass.states.get("sensor.water_meter_total")
    assert total is not None
    assert total.attributes["filter_status"] == "rejected_low_confidence"

    result = await hass.config_entries.options.async_init(meter.entry_id)
    assert result["type"] is FlowResultType.FORM
    options = {
        "update_interval": 0,
        "min_confidence": 75,
        "max_increase_per_hour": 3.0,
        "save_photos": False,
    }
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], options
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert meter.options == options
    await hass.async_block_till_done()
    assert meter.runtime_data.update_interval is None
    meter.runtime_data.taken_at = dt_util.utcnow() + timedelta(hours=1)
    meter.runtime_data.async_set_updated_data(unclear)
    total = hass.states.get("sensor.water_meter_total")
    assert total is not None
    assert total.attributes["filter_status"] == "accepted"
    assert total.state == "955.777"
