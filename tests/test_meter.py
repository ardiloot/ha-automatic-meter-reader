"""Tests for a meter that was added."""

from base64 import b64decode
from dataclasses import asdict, replace
from datetime import timedelta
import os
from pathlib import Path
from typing import Any
from zipfile import ZipFile

from conftest import MeterCamera, add_meter, restart
from freezegun.api import FrozenDateTimeFactory
from meters import photo
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant.components.diagnostics import (
    get_diagnostics_for_config_entry,
)
from pytest_homeassistant.typing import ClientSessionGenerator

from custom_components.automatic_meter_reader.const import DOMAIN
from custom_components.automatic_meter_reader.engine.leak import Leak
from custom_components.automatic_meter_reader.engine.picture import decode
from custom_components.automatic_meter_reader.engine.reader import Reading
from homeassistant.components.repairs import (
    DOMAIN as REPAIRS,
    RepairsFlowResult,
    repairs_flow_manager,
)
from homeassistant.components.repairs.models import RepairsFlowContext
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import (
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

TOTAL = "sensor.water_meter_total"
LEAK = "binary_sensor.water_meter_leak"
READ_NOW = {"entity_id": "button.water_meter_read_now"}


def state_of(hass: HomeAssistant, entity_id: str) -> State:
    """Return the state of an entity."""
    state = hass.states.get(entity_id)
    assert state is not None
    return state


async def test_camera_offline(
    hass: HomeAssistant,
    camera: MeterCamera,
    meter: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test that the total is unavailable while the camera is, and comes back."""

    async def next_reading(minutes: int = 10) -> str:
        freezer.tick(timedelta(minutes=minutes, seconds=1))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
        return state_of(hass, TOTAL).state

    assert state_of(hass, TOTAL).state == "955.629"
    camera.unplug()
    with pytest.raises(HomeAssistantError, match="Could not read the meter"):
        await hass.services.async_call("button", "press", READ_NOW, blocking=True)
    assert await next_reading() == "unavailable"
    assert state_of(hass, READ_NOW["entity_id"]).state != "unavailable"
    for broken in (photo("water_upright")[:20000], b"Not found"):
        camera.show(broken)
        assert await next_reading(minutes=1) == "unavailable"

    # Another view, so there is nothing to read
    camera.show(photo("gas_dark"))
    assert await next_reading(minutes=1) == "955.629"
    assert state_of(hass, TOTAL).attributes["filter_status"].startswith("rejected")
    camera.show(photo("water_upright"))
    assert await next_reading() == "955.629"
    assert state_of(hass, TOTAL).attributes["filter_status"] == "accepted"
    # A damaged photo now and then is not an outage
    camera.show(photo("water_upright")[:20000])
    assert await next_reading() == "955.629"
    assert state_of(hass, TOTAL).attributes["filter_status"] == "rejected_photo"


async def test_gas_meter_in_winter(
    hass: HomeAssistant, camera: MeterCamera, freezer: FrozenDateTimeFactory
) -> None:
    """Test photos of a real gas meter from three days, and an old one again."""
    await add_meter(hass, camera, "gas_dark", "gas")
    assert not hass.states.async_entity_ids("binary_sensor")
    for name, total, status in (
        ("gas_dark", 248.27, "accepted"),
        ("gas_turning_1", 252.13, "accepted"),
        ("gas_turning_2", 254.98, "accepted"),
        ("gas_dark", 254.98, "rejected_regression"),
    ):
        camera.show(photo(name) + b"new")
        freezer.tick(timedelta(hours=25))
        await hass.services.async_call(
            "button", "press", {"entity_id": "button.gas_meter_read_now"}, blocking=True
        )
        state = state_of(hass, "sensor.gas_meter_total")
        assert state.attributes["filter_status"] == status
        # The last wheel is turning
        assert float(state.state) == pytest.approx(total, abs=0.01)


@pytest.mark.parametrize("offline", [False, True])
async def test_not_read_for_a_day(
    hass: HomeAssistant,
    camera: MeterCamera,
    meter: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    offline: bool,
) -> None:
    """A restart during an outage must not restart the 24-hour clock."""
    devices = dr.async_get(hass)
    [device] = dr.async_entries_for_config_entry(devices, meter.entry_id)
    devices.async_update_device(device.id, name_by_user="Cellar")

    issue = DOMAIN, f"unread_{meter.entry_id}"
    if offline:
        camera.unplug()
    else:
        camera.show(photo("gas_dark"))

    async def advance(*, hours: int = 0, minutes: int = 0) -> None:
        freezer.tick(timedelta(hours=hours, minutes=minutes))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)

    await advance(hours=1)
    await hass.config_entries.async_reload(meter.entry_id)
    await hass.async_block_till_done()
    await advance(hours=22, minutes=59)
    assert ir.async_get(hass).async_get_issue(*issue) is None
    await advance(minutes=1)
    notice = ir.async_get(hass).async_get_issue(*issue)
    assert notice is not None
    assert notice.translation_placeholders == {"meter": "Cellar"}
    assert notice.data is not None
    assert notice.data["status"] == ("no_photo" if offline else "rejected_photo")

    camera.show(photo("water_upright"))
    await advance(minutes=11)
    assert state_of(hass, TOTAL).attributes["filter_status"] == "accepted"
    assert ir.async_get(hass).async_get_issue(*issue) is None


async def test_one_bad_reading_a_day(
    hass: HomeAssistant,
    camera: MeterCamera,
    meter: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test that one bad reading is no problem, also when there is one per day."""
    hass.config_entries.async_update_entry(meter, options={"update_interval": 1440})
    await hass.async_block_till_done()
    camera.show(photo("gas_dark"))
    notices = []
    for _ in range(3):
        freezer.tick(timedelta(hours=25))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert state_of(hass, TOTAL).attributes["filter_status"].startswith("rejected")
        issue = DOMAIN, f"unread_{meter.entry_id}"
        notices.append(ir.async_get(hass).async_get_issue(*issue) is not None)
    assert notices == [False, False, True]


async def fix(
    hass: HomeAssistant, meter: MockConfigEntry, *options: str
) -> RepairsFlowResult:
    """Open the notice of a meter, and select these options."""
    assert await async_setup_component(hass, REPAIRS, {})
    flows = repairs_flow_manager(hass)
    context: RepairsFlowContext = {"issue_id": f"unread_{meter.entry_id}"}
    result = await flows.async_init(DOMAIN, context=context)
    for option in options:
        result = await flows.async_configure(
            result["flow_id"], {"next_step_id": option}
        )
    await hass.async_block_till_done()
    return result


async def test_fix_repeated_photo(
    hass: HomeAssistant,
    camera: MeterCamera,
    meter: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test a camera that is offline, but repeats its last photo."""
    freezer.tick(timedelta(hours=25))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert state_of(hass, TOTAL).state == "955.629"
    assert state_of(hass, TOTAL).attributes["filter_status"] == "rejected_photo"
    assert (await fix(hass, meter))["step_id"] == "no_photo"
    assert (await fix(hass, meter, "read_again"))["step_id"] == "no_photo"
    await fix(hass, meter, "ignore")
    await hass.services.async_call("button", "press", READ_NOW, blocking=True)
    notice = ir.async_get(hass).async_get_issue(DOMAIN, f"unread_{meter.entry_id}")
    assert notice is not None
    assert notice.dismissed_version
    _, flow_id = (await fix(hass, meter, "camera"))["next_flow"]
    assert hass.config_entries.flow.async_get(flow_id)["step_id"] == "reconfigure"

    # The camera is back, but it looks at something else
    camera.show(photo("gas_dark"))
    result = await fix(hass, meter, "read_again")
    assert result["step_id"] == "not_found"
    shown = result["description_placeholders"]
    assert shown is not None
    # Small enough to leave room for the actions below it
    assert len(decode(b64decode(shown["picture"].partition(",")[2]))) == 360
    camera.show(photo("water_upright"))
    assert (await fix(hass, meter, "read_again"))["type"] == "create_entry"
    assert state_of(hass, TOTAL).attributes["filter_status"] == "accepted"
    assert not ir.async_get(hass).async_get_issue(DOMAIN, f"unread_{meter.entry_id}")


@pytest.mark.parametrize("total", [950, 960.026])
async def test_fix_unlikely_number(
    hass: HomeAssistant,
    camera: MeterCamera,
    meter: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    total: float,
) -> None:
    """Test continuing from a number that is much higher or lower than the total."""
    await restart(hass, meter, total)
    camera.show(photo("water_upright") + b"another photo")
    freezer.tick(timedelta(hours=25))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    result = await fix(hass, meter)
    assert result["step_id"] == "unlikely"
    shown = result["description_placeholders"]
    assert shown is not None
    assert (shown["reading"], shown["total"]) == ("955.629", f"{total:.3f}")
    await fix(hass, meter, "accept")
    assert state_of(hass, TOTAL).state == "955.629"
    assert state_of(hass, TOTAL).attributes["filter_status"] == "accepted"
    assert not ir.async_get(hass).async_get_issue(DOMAIN, f"unread_{meter.entry_id}")


async def test_fix_opens_other_dialogs(
    hass: HomeAssistant,
    meter: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test opening the options and the setup of a meter with unclear digits."""
    freezer.tick(timedelta(hours=25))
    coordinator = meter.runtime_data
    coordinator.async_set_updated_data(
        replace(coordinator.data, digits="00955777", confidences=[0.88] * 8)
    )
    assert (await fix(hass, meter))["step_id"] == "unclear"
    flows = hass.config_entries
    kind, flow_id = (await fix(hass, meter, "options"))["next_flow"]
    assert (kind, flows.options.async_get(flow_id)["step_id"]) == (
        "options_flow",
        "init",
    )
    # The photo opens right away, without asking what is known already
    kind, flow_id = (await fix(hass, meter, "mark"))["next_flow"]
    assert (kind, flows.flow.async_get(flow_id)["step_id"]) == (
        "config_flow",
        "calibrate",
    )
    # Until the meter is read again
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"unread_{meter.entry_id}")


async def test_overdue_at_startup(
    hass: HomeAssistant,
    camera: MeterCamera,
    meter: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """An already overdue meter does not get another day when starting offline."""
    await hass.config_entries.async_unload(meter.entry_id)
    camera.unplug()
    freezer.tick(timedelta(hours=25))
    await hass.config_entries.async_setup(meter.entry_id)
    await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"unread_{meter.entry_id}")


async def test_restart(hass: HomeAssistant, meter: MockConfigEntry) -> None:
    """Test that a meter goes on from its last total, and does not count down."""
    await restart(hass, meter, 1200)
    assert state_of(hass, TOTAL).state == "1200.0"
    assert state_of(hass, TOTAL).attributes["filter_status"] == "rejected_regression"
    assert state_of(hass, TOTAL).attributes["raw_measurement"] == "955.629"


async def test_jump_and_restart(
    hass: HomeAssistant, meter: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Test that a higher limit accepts a jump, and a restart does not."""
    await restart(hass, meter, 950)
    freezer.tick(timedelta(hours=2))
    await hass.config_entries.async_reload(meter.entry_id)
    await hass.async_block_till_done()
    assert state_of(hass, TOTAL).state == "950.0"
    assert state_of(hass, TOTAL).attributes["filter_status"] == "rejected_jump"

    options = {"max_increase_per_hour": 100}
    hass.config_entries.async_update_entry(meter, options=options)
    await hass.async_block_till_done()
    assert state_of(hass, TOTAL).state == "955.629"


async def test_parked_wheel(
    hass: HomeAssistant, meter: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Test that a wheel resting between two digits is not reported as unread."""
    freezer.tick(timedelta(hours=1))
    coordinator = meter.runtime_data
    coordinator.taken_at = dt_util.utcnow()
    coordinator.async_set_updated_data(
        replace(coordinator.data, digits="009556x9", value=None)
    )
    attributes = state_of(hass, TOTAL).attributes
    assert attributes["filter_status"] == "accepted"
    assert attributes["last_valid_reading"] == attributes["last_capture"]


async def test_leak(
    hass: HomeAssistant,
    camera: MeterCamera,
    meter: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test the leak sensor from a burst pipe to a camera that stops working."""
    assert state_of(hass, LEAK).state == "unknown"
    now = dt_util.utcnow().timestamp()
    before = Leak(time=now, total=955326, start=955326, pause=now, usual=75, days=30)
    freezer.tick(timedelta(minutes=10))
    await restart(hass, meter, 955.326, asdict(before))
    assert state_of(hass, LEAK).state == "on"
    assert state_of(hass, LEAK).attributes["liters_since_pause"] == 303

    async def next_readings(new_photo: bool, minutes: int = 10) -> list[str]:
        states = []
        for _ in range(4):
            if new_photo:
                camera.show(photo("water_upright") + os.urandom(8))
            freezer.tick(timedelta(minutes=minutes, seconds=1))
            async_fire_time_changed(hass)
            await hass.async_block_till_done(wait_background_tasks=True)
            states.append(state_of(hass, LEAK).state)
        return states

    assert await next_readings(new_photo=True) == ["on", "off", "off", "off"]
    repeated = await next_readings(new_photo=False, minutes=20)
    assert repeated == ["off", "off", "off", "unknown"]
    assert await next_readings(new_photo=True) == ["unknown", "off", "off", "off"]

    # So much that the total does not believe it
    freezer.tick(timedelta(minutes=10))
    coordinator = meter.runtime_data
    coordinator.taken_at = dt_util.utcnow()
    coordinator.async_set_updated_data(
        replace(coordinator.data, digits="00957629", value=957.629)
    )
    assert state_of(hass, TOTAL).attributes["filter_status"] == "rejected_jump"
    assert state_of(hass, LEAK).state == "on"


async def test_no_leak(hass: HomeAssistant, meter: MockConfigEntry) -> None:
    """Test a corrected total, wrong data, and meters without a leak sensor."""
    now = dt_util.utcnow().timestamp()
    before = Leak(time=now, total=955000, start=955000, pause=now, usual=75, days=30)
    assert await hass.config_entries.async_unload(meter.entry_id)
    corrected = {**meter.data, "total": 955.629}
    hass.config_entries.async_update_entry(meter, data=corrected)
    await restart(hass, meter, 955, asdict(before))
    assert state_of(hass, LEAK).state == "unknown"
    await restart(hass, meter, 955.629, {"auto_off_time": None})
    assert state_of(hass, LEAK).state == "unknown"

    entities = er.async_get(hass)
    for interval, found in ((60, False), (30, True), (1440, False), (0, True)):
        options = {"update_interval": interval}
        hass.config_entries.async_update_entry(meter, options=options)
        await hass.async_block_till_done()
        assert (entities.async_get(LEAK) is not None) is found
    gas = {**meter.data, "meter_type": "gas"}
    hass.config_entries.async_update_entry(meter, data=gas)
    await hass.async_block_till_done()
    assert entities.async_get(LEAK) is None


async def test_save_photos(
    hass: HomeAssistant,
    camera: MeterCamera,
    meter: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    tmp_path: Path,
) -> None:
    """Test that every photo is kept, and that those of a day become one file."""
    hass.config.media_dirs = {"local": str(tmp_path / "media")}
    folder = tmp_path / "media" / DOMAIN / "water_meter"
    freezer.move_to("2027-03-01 12:00-08:00")
    await hass.services.async_call("button", "press", READ_NOW, blocking=True)
    assert not folder.exists()

    hass.config_entries.async_update_entry(meter, options={"save_photos": True})
    await hass.async_block_till_done()
    freezer.tick(timedelta(hours=6))
    camera.show(photo("gas_dark"))
    await hass.services.async_call("button", "press", READ_NOW, blocking=True)
    assert state_of(hass, TOTAL).attributes["filter_status"] == "rejected_alignment"
    freezer.tick(timedelta(hours=1))  # The camera repeats its photo
    await hass.services.async_call("button", "press", READ_NOW, blocking=True)
    photos = {
        "water_meter_20270301_120000.jpg": photo("water_upright"),
        "water_meter_20270301_180000.jpg": photo("gas_dark"),
    }
    day = folder / "water_meter_20270301"
    assert {file.name: file.read_bytes() for file in day.iterdir()} == photos

    # Home Assistant stopped while it was packing
    with ZipFile(f"{day}.zip", "w") as archive:
        archive.write(day / "water_meter_20270301_120000.jpg", min(photos))
    os.utime(day / max(photos), (0, 0))  # Without a clock, it is 1970
    freezer.tick(timedelta(hours=11))
    camera.show(photo("water_upright"))
    await hass.services.async_call("button", "press", READ_NOW, blocking=True)
    assert {file.name for file in folder.iterdir()} == {
        "water_meter_20270301.zip",
        "water_meter_20270302",
    }
    with ZipFile(f"{day}.zip") as archive:
        assert archive.namelist() == sorted(photos)
        assert {name: archive.read(name) for name in photos} == photos


async def test_photo_not_saved(
    hass: HomeAssistant,
    meter: MockConfigEntry,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test that a meter is still read when its photos cannot be saved."""
    file = tmp_path / "not_a_folder"
    file.touch()
    hass.config.media_dirs = {"local": str(file)}
    hass.config_entries.async_update_entry(meter, options={"save_photos": True})
    await hass.async_block_till_done()
    assert "Water meter: photo not saved" in caplog.text
    assert state_of(hass, TOTAL).attributes["filter_status"] == "accepted"


async def test_pictures(
    hass: HomeAssistant,
    camera: MeterCamera,
    meter: MockConfigEntry,
    hass_client: ClientSessionGenerator,
) -> None:
    """Test the diagnostic picture entity, including the alignment-failure fallback."""
    client = await hass_client()
    taken_at = state_of(hass, "image.water_meter_picture").state
    response = await client.get("/api/image_proxy/image.water_meter_picture")
    assert response.status == 200
    good_size = len(await response.read())
    assert good_size > 1000

    # When alignment fails, the picture entity shows the full view with register outline
    camera.show(photo("gas_dark"))
    await hass.services.async_call("button", "press", READ_NOW, blocking=True)
    assert state_of(hass, TOTAL).attributes["filter_status"] == "rejected_alignment"
    # A new time makes the browser load the new picture
    assert state_of(hass, "image.water_meter_picture").state > taken_at
    response = await client.get("/api/image_proxy/image.water_meter_picture")
    assert response.status == 200
    assert len(await response.read()) > good_size


async def test_time_on_picture(
    hass: HomeAssistant,
    camera: MeterCamera,
    meter: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test that a camera that repeats its last photo also repeats its time."""
    coordinator, stamps = meter.runtime_data, []

    def read(_: bytes, stamp: str) -> Reading:
        stamps.append(stamp)
        return coordinator.data

    monkeypatch.setattr(coordinator._reader, "read", read)
    picture = "image.water_meter_picture"
    for new_photo in (True, False, False, True):
        before = state_of(hass, picture).state
        freezer.move_to(f"2027-03-01 12:0{len(stamps)}:07-08:00")
        if new_photo:
            camera.show(photo("water_upright") + os.urandom(8))
        await hass.services.async_call("button", "press", READ_NOW, blocking=True)
        assert (state_of(hass, picture).state != before) is new_photo
    first, last = "2027-03-01 12:00:07", "2027-03-01 12:03:07"
    assert stamps == [first, first, first, last]


async def test_diagnostics(
    hass: HomeAssistant, meter: MockConfigEntry, hass_client: ClientSessionGenerator
) -> None:
    """Test that the diagnostics have no picture. It can show a serial number."""
    diagnostics = await get_diagnostics_for_config_entry(hass, hass_client, meter)
    assert isinstance(last_reading := diagnostics["last_reading"], dict)
    assert isinstance(calibration := diagnostics["calibration"], dict)
    assert last_reading["digits"] == "00955629"
    assert last_reading["picture"] == last_reading["wheel"] == "**REDACTED**"
    assert calibration["picture"] == "**REDACTED**"


async def test_device(
    hass: HomeAssistant, camera: MeterCamera, meter: MockConfigEntry
) -> None:
    """Test that a meter is a device, and linked to the device of its camera."""
    devices, entities = dr.async_get(hass), er.async_get(hass)
    whole = devices.async_get(camera.device_id)
    assert whole is not None
    part = devices.async_get_or_create_child(
        config_entry_id=whole.config_entry_id,
        identifiers={("test", "eye")},
        parent_device_id=whole.id,
    )
    for camera_device_id, linked_to in (
        (None, None),
        (part.id, whole.id),
        (whole.id, whole.id),
    ):
        entities.async_update_entity(camera.entity_id, device_id=camera_device_id)
        await hass.config_entries.async_reload(meter.entry_id)
        [device] = dr.async_entries_for_config_entry(devices, meter.entry_id)
        assert device.name == "Water meter"
        assert device.via_device_id == linked_to
        total = entities.async_get(TOTAL)
        assert total is not None
        assert total.device_id == device.id


async def test_quality_sensors(hass: HomeAssistant, meter: MockConfigEntry) -> None:
    """Test sensor attributes, unrecorded fields, and the confidence sensor."""
    total = state_of(hass, TOTAL)
    assert total.state_info is not None
    unrecorded = total.state_info["unrecorded_attributes"]
    assert {
        "raw_measurement",
        "digit_confidences",
        "last_capture",
        "last_valid_reading",
    } <= unrecorded
    assert "filter_status" not in unrecorded
    confidences = total.attributes["digit_confidences"]
    assert len(confidences) == 8
    assert all(90 <= value <= 100 for value in confidences)

    registry = er.async_get(hass)
    entity = registry.async_get("sensor.water_meter_confidence")
    assert entity is not None
    assert entity.disabled

    registry.async_update_entity(entity.entity_id, disabled_by=None)
    await hass.config_entries.async_reload(meter.entry_id)
    await hass.async_block_till_done()
    confidence = state_of(hass, "sensor.water_meter_confidence")
    assert float(confidence.state) == min(confidences[:-1])
    assert confidence.attributes["digit_confidences"] == confidences
    assert confidence.state_info is not None
    assert "digit_confidences" in confidence.state_info["unrecorded_attributes"]


async def test_remove(
    hass: HomeAssistant, meter: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    """Test that a removed meter leaves nothing behind."""
    assert f"{DOMAIN}.{meter.entry_id}" in hass_storage
    await hass.config_entries.async_remove(meter.entry_id)
    await hass.async_block_till_done()
    assert f"{DOMAIN}.{meter.entry_id}" not in hass_storage
    assert hass.states.get(TOTAL) is None


async def test_problems_at_the_start(
    hass: HomeAssistant,
    camera: MeterCamera,
    meter: MockConfigEntry,
    hass_storage: dict[str, Any],
    hass_client: ClientSessionGenerator,
) -> None:
    """Test starting without the camera, and without the calibration."""
    await hass.config_entries.async_unload(meter.entry_id)
    camera.unplug()
    await hass.config_entries.async_setup(meter.entry_id)
    assert meter.state is ConfigEntryState.LOADED
    assert state_of(hass, TOTAL).state == "unavailable"
    diagnostics = await get_diagnostics_for_config_entry(hass, hass_client, meter)
    assert diagnostics["last_reading"] is None

    del hass_storage[f"{DOMAIN}.{meter.entry_id}"]
    await hass.config_entries.async_reload(meter.entry_id)
    assert meter.state is ConfigEntryState.SETUP_ERROR
    assert meter.error_reason_translation_key == "not_calibrated"


async def test_renamed(hass: HomeAssistant, meter: MockConfigEntry) -> None:
    """Test that the device follows when the meter is renamed."""
    hass.config_entries.async_update_entry(meter, title="Garden")
    await hass.async_block_till_done()
    assert state_of(hass, TOTAL).name == "Garden Total"
    assert state_of(hass, TOTAL).state == "955.629"


async def test_new_entity_id(
    hass: HomeAssistant, camera: MeterCamera, meter: MockConfigEntry
) -> None:
    """Test that the total does not revert to the confirmed value after rename."""
    data = {**meter.data, "total": 955.0}
    hass.config_entries.async_update_entry(meter, data=data)
    await hass.async_block_till_done()
    assert state_of(hass, TOTAL).state == "955.629"
    camera.show(photo("gas_dark"))  # Nothing to read
    await hass.services.async_call("button", "press", READ_NOW, blocking=True)
    er.async_get(hass).async_update_entity(TOTAL, new_entity_id="sensor.cellar")
    await hass.async_block_till_done()
    assert state_of(hass, "sensor.cellar").state == "955.629"


@pytest.mark.parametrize(
    "setting", [{"options": {"update_interval": 0}}, {"pref_disable_polling": True}]
)
async def test_polling_disabled(
    hass: HomeAssistant,
    camera: MeterCamera,
    meter: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    setting: dict[str, Any],
) -> None:
    """Test turning automatic readings off while Read now still works."""
    camera.unplug()
    hass.config_entries.async_update_entry(meter, **setting)
    await hass.config_entries.async_reload(meter.entry_id)
    await hass.async_block_till_done()
    assert state_of(hass, TOTAL).state == "955.629"

    # Neither starting, nor a failed photo, nor advancing time takes a photo
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call("button", "press", READ_NOW, blocking=True)
    camera.show(photo("gas_dark"))
    freezer.tick(timedelta(hours=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert state_of(hass, TOTAL).state == "unavailable"

    # Manual Read now still captures and reads immediately
    await hass.services.async_call("button", "press", READ_NOW, blocking=True)
    assert state_of(hass, TOTAL).attributes["filter_status"] == "rejected_alignment"
    freezer.tick(timedelta(hours=25))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert (
        ir.async_get(hass).async_get_issue(DOMAIN, f"unread_{meter.entry_id}") is None
    )


async def test_camera_renamed(
    hass: HomeAssistant, camera: MeterCamera, meter: MockConfigEntry
) -> None:
    """Test that a meter follows its camera to a new entity ID."""
    er.async_get(hass).async_update_entity(
        camera.entity_id, new_entity_id="camera.cellar"
    )
    await hass.async_block_till_done()
    assert meter.data["camera"] == "camera.cellar"
    assert meter.state is ConfigEntryState.LOADED
    assert state_of(hass, TOTAL).state == "955.629"
