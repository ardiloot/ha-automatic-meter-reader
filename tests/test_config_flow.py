"""Tests for the native config flow and two-step calibration page API."""

import asyncio
from typing import Any

from aiohttp.test_utils import TestClient
from conftest import MeterCamera, photo
import numpy as np
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.typing import ClientSessionGenerator

from custom_components.automatic_meter_reader.const import DOMAIN
from custom_components.automatic_meter_reader.engine.picture import encode
from custom_components.automatic_meter_reader.store import async_load_calibration
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState, ConfigFlowResult
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, UnknownFlow

NO_METER = encode(np.full((600, 800, 3), 90, dtype=np.uint8))
FULL_CROP = [0.0, 0.0, 1.0, 1.0]
UPRIGHT_ROUGH = [[165, 152], [602, 156], [602, 214], [165, 210]]


async def preview_and_save(
    client: TestClient, flow_id: str, settings: dict[str, Any]
) -> None:
    """Confirm the reading for exactly these marks."""
    url = f"/api/{DOMAIN}/{flow_id}"
    marks = {k: settings[k] for k in ("wide_angle", "corners", "digits", "decimals")}
    assert (await client.post(f"{url}/recognize", json=marks)).status == 200
    assert (await client.post(f"{url}/save", json=settings)).status == 200


async def start_to_calibrate(
    hass: HomeAssistant,
    camera: MeterCamera,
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
        result["flow_id"], {"meter_type": "water", "camera": camera.entity_id}
    )
    assert result["step_id"] == "unit"
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], {"unit_of_measurement": "m³"}
    )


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
            "crop": FULL_CROP,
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
    calibration: dict[str, Any],
    hass_client: ClientSessionGenerator,
) -> None:
    """Reject unpreviewed edits, stale photos and unreadable replacements."""
    result = await start_to_calibrate(hass, camera)
    client = await hass_client()
    url = f"/api/{DOMAIN}/{result['flow_id']}"
    marks = {
        "wide_angle": True,
        "corners": calibration["corners"],
        "digits": 8,
        "decimals": 3,
    }
    settings = {**marks, "rot90": 0, "fine_deg": 0, "crop": FULL_CROP}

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
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.EXTERNAL_STEP
    assert not hass.config_entries.async_entries(DOMAIN)
    hass.config_entries.flow.async_abort(result["flow_id"])


async def test_two_independent_meters_on_one_camera(
    hass: HomeAssistant,
    camera: MeterCamera,
    hass_client: ClientSessionGenerator,
) -> None:
    """Test configuring two independent meters on the same camera."""
    client = await hass_client()
    for expected_title in ("Water meter", "Water meter 2"):
        result = await start_to_calibrate(hass, camera)
        flow_id = result["flow_id"]
        resp = await client.post(
            f"/api/{DOMAIN}/{flow_id}/detect",
            json={
                "wide_angle": True,
                "digits": 8,
                "rot90": 0,
                "fine_deg": 0,
                "crop": FULL_CROP,
            },
        )
        detected = await resp.json()
        assert detected["found"]
        await preview_and_save(
            client,
            flow_id,
            {
                "wide_angle": True,
                "rot90": 0,
                "fine_deg": 0,
                "crop": FULL_CROP,
                "corners": detected["corners"],
                "digits": 8,
                "decimals": 3,
            },
        )
        done = await hass.config_entries.flow.async_configure(flow_id)
        assert done["type"] is FlowResultType.CREATE_ENTRY
        assert done["result"].title == expected_title

    assert hass.states.get("sensor.water_meter_total") is not None
    assert hass.states.get("sensor.water_meter_2_total") is not None


async def test_calibration_api_retake_detect_and_validation(
    hass: HomeAssistant,
    camera: MeterCamera,
    hass_client: ClientSessionGenerator,
    hass_read_only_access_token: str,
) -> None:
    """Test retake, optional auto-detect failure, input validation, and admin auth."""
    camera.show(NO_METER)
    result = await start_to_calibrate(hass, camera)
    flow_id = result["flow_id"]

    ro_client = await hass_client(hass_read_only_access_token)
    assert (await ro_client.post(f"/api/{DOMAIN}/{flow_id}/open")).status == 401

    client = await hass_client()

    async def call(action: str, body: dict[str, Any] | None = None) -> tuple[int, Any]:
        resp = await client.post(f"/api/{DOMAIN}/{flow_id}/{action}", json=body or {})
        return resp.status, await resp.json()

    status, found = await call(
        "detect",
        {"wide_angle": True, "digits": 8, "rot90": 0, "fine_deg": 0, "crop": FULL_CROP},
    )
    assert status == 200
    assert not found["found"]

    # Retake after camera fails vs recovers
    camera.unplug()
    assert (await call("retake", {"wide_angle": True}))[0] == 400
    camera.show(photo("gas_dark"))
    status, retaken = await call("retake", {"wide_angle": True})
    assert status == 200
    assert retaken["photo"]

    # Auto-detect succeeds on the prepared sideways gas meter orientation
    status, found = await call(
        "detect",
        {
            "wide_angle": True,
            "digits": 8,
            "rot90": 270,
            "fine_deg": 0,
            "crop": FULL_CROP,
        },
    )
    assert status == 200
    assert found["found"]

    # Validation errors return 400
    base_marks = {
        "wide_angle": True,
        "corners": found["corners"],
        "digits": 8,
        "decimals": 3,
    }
    for bad in (
        {"corners": [[9999, 0], [0, 0], [0, 0], [0, 0]]},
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
        "crop": FULL_CROP,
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

    # Starting reconfigure and aborting without saving keeps original calibration intact
    aborted = await meter.start_reconfigure_flow(hass)
    aborted = await hass.config_entries.flow.async_configure(
        aborted["flow_id"], {"meter_type": "water", "camera": camera.entity_id}
    )
    aborted = await hass.config_entries.flow.async_configure(
        aborted["flow_id"], {"unit_of_measurement": "gal"}
    )
    hass.config_entries.flow.async_abort(aborted["flow_id"])
    assert await async_load_calibration(hass, meter.entry_id) == original
    assert meter.data["unit_of_measurement"] == "m³"

    # Resolution change on reconfigure starts fresh instead of misplacing old corners
    camera.show(encode(np.full((480, 640, 3), 90, dtype=np.uint8)))
    resized = await meter.start_reconfigure_flow(hass)
    resized = await hass.config_entries.flow.async_configure(
        resized["flow_id"], {"meter_type": "water", "camera": camera.entity_id}
    )
    resized = await hass.config_entries.flow.async_configure(
        resized["flow_id"], {"unit_of_measurement": "m³"}
    )
    client = await hass_client()
    opened_resized = await (
        await client.post(f"/api/{DOMAIN}/{resized['flow_id']}/open")
    ).json()
    assert opened_resized["initial"] is None
    hass.config_entries.flow.async_abort(resized["flow_id"])
    camera.show(photo("water_upright"))

    # Starting reconfigure and explicitly confirming updates calibration and unit
    result = await meter.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"meter_type": "water", "camera": camera.entity_id}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"unit_of_measurement": "gal"}
    )
    assert result["type"] is FlowResultType.EXTERNAL_STEP
    flow_id = result["flow_id"]
    opened = await (await client.post(f"/api/{DOMAIN}/{flow_id}/open")).json()
    assert opened["initial"]["digits"] == original.digits
    assert opened["initial"]["wide_angle"] is original.wide_angle

    new_crop = [0.05, 0.05, 0.9, 0.9]
    await preview_and_save(
        client,
        flow_id,
        {
            "wide_angle": True,
            "rot90": 0,
            "fine_deg": 1.3,
            "crop": new_crop,
            "corners": opened["initial"]["corners"],
            "digits": 8,
            "decimals": 3,
        },
    )
    result = await hass.config_entries.flow.async_configure(flow_id)
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()

    assert meter.data["unit_of_measurement"] == "gal"
    assert not meter.options  # unit changed, old unit limit cleared
    updated = await async_load_calibration(hass, meter.entry_id)
    assert updated is not None
    assert updated.fine_deg == 1.3
    assert list(updated.crop) == new_crop
    state = hass.states.get("sensor.water_meter_total")
    assert state is not None
    assert float(state.state) == pytest.approx(3.617, abs=0.002)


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

    result = await meter.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"meter_type": "gas", "camera": camera.entity_id}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"unit_of_measurement": "m³"}
    )
    flow_id = result["flow_id"]
    client = await hass_client()
    detected = await (
        await client.post(
            f"/api/{DOMAIN}/{flow_id}/detect",
            json={
                "wide_angle": True,
                "digits": 8,
                "rot90": 0,
                "fine_deg": 0,
                "crop": FULL_CROP,
            },
        )
    ).json()
    assert detected["found"]
    await preview_and_save(
        client,
        flow_id,
        {
            "wide_angle": True,
            "rot90": 0,
            "fine_deg": 0,
            "crop": FULL_CROP,
            "corners": detected["corners"],
            "digits": 8,
            "decimals": 3,
        },
    )
    done = await hass.config_entries.flow.async_configure(flow_id)
    assert done["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert meter.state is ConfigEntryState.LOADED
    assert not meter.options  # the limit was for water


async def test_options(hass: HomeAssistant, meter: MockConfigEntry) -> None:
    """Test updating schedule and filter thresholds in options."""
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
