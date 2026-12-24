"""Two-step calibration page and its admin-only API."""

import base64
from http import HTTPStatus
from pathlib import Path
from typing import Any

from aiohttp import web
import probatio

from homeassistant.components.http import (
    KEY_HASS,
    HomeAssistantView,
    StaticPathConfig,
    require_admin,
)
from homeassistant.components.panel_custom import async_register_panel
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .const import DOMAIN
from .engine.detect import detect_register, snap_quad
from .engine.geometry import Corners, Crop, to_corners
from .engine.picture import decode, lens_params
from .engine.reader import Reading
from .engine.recognizer import READABLE, get_recognizer
from .meter_setup import DATA_SETUPS, MeterSetup

PANEL_URL = "automatic-meter-reader"
API_URL = f"/api/{DOMAIN}/{{flow_id}}/{{action}}"
FRONTEND = Path(__file__).parent / "frontend"

_POINT = probatio.All([probatio.Coerce(float)], probatio.Length(min=2, max=2))
_CORNERS = probatio.All([_POINT], probatio.Length(min=4, max=4))
_CROP = probatio.All(
    [probatio.All(probatio.Coerce(float), probatio.Range(min=0.0, max=1.0))],
    probatio.Length(min=4, max=4),
)
_DIGITS = probatio.All(probatio.Coerce(int), probatio.Range(min=4, max=12))
_DECIMALS = probatio.All(probatio.Coerce(int), probatio.Range(min=0, max=6))
_FRAME = {
    probatio.Required("wide_angle"): bool,
    probatio.Required("digits"): _DIGITS,
    probatio.Required("rot90"): probatio.In((0, 90, 180, 270)),
    probatio.Required("fine_deg"): probatio.All(
        probatio.Coerce(float), probatio.Range(min=-45.0, max=45.0)
    ),
    probatio.Required("crop"): _CROP,
}
_SNAP = {
    probatio.Required("wide_angle"): bool,
    probatio.Required("corners"): _CORNERS,
    probatio.Required("digits"): _DIGITS,
}

IMAGE_SCHEMA = probatio.Schema({probatio.Optional("wide_angle", default=False): bool})
SNAP_SCHEMA = probatio.Schema(_SNAP)
RECOGNIZE_SCHEMA = probatio.Schema({**_SNAP, probatio.Required("decimals"): _DECIMALS})
DETECT_SCHEMA = probatio.Schema(_FRAME)
SAVE_SCHEMA = probatio.Schema(
    {
        **_FRAME,
        probatio.Required("corners"): _CORNERS,
        probatio.Required("decimals"): _DECIMALS,
    }
)


async def async_setup_panel(hass: HomeAssistant) -> None:
    """Register the hidden calibration page and its API."""
    script = FRONTEND / "panel.js"
    version = int((await hass.async_add_executor_job(script.stat)).st_mtime)
    static = f"/{DOMAIN}_static"
    await hass.http.async_register_static_paths(
        [StaticPathConfig(static, str(FRONTEND), cache_headers=False)]
    )
    # Omitting sidebar_title keeps the panel hidden from the sidebar
    await async_register_panel(
        hass,
        frontend_url_path=PANEL_URL,
        webcomponent_name="automatic-meter-reader-panel",
        module_url=f"{static}/{script.name}?v={version}",
        require_admin=True,
    )
    hass.http.register_view(MeterSetupView)


def _crop(values: list[float]) -> Crop:
    x, y, w, h = values
    if w < 0.05 or h < 0.05 or x + w > 1.001 or y + h > 1.001:
        raise ValueError("Invalid crop rectangle")
    return x, y, w, h


def _corners(setup: MeterSetup, data: dict[str, Any]) -> Corners:
    h, w = setup.picture(data["wide_angle"]).shape[:2]
    corners = to_corners(data["corners"])
    if any(not (-w <= x <= 2 * w and -h <= y <= 2 * h) for x, y in corners):
        raise ValueError("Register corners are out of bounds")
    return corners


def _reading_payload(reading: Reading) -> dict[str, Any]:
    return {
        "digits": list(reading.digits),
        "confidences": reading.confidences,
        "min_confidence": reading.confidence,
        "readable_threshold": READABLE,
        "turning": reading.value is not None and reading.digits.endswith("x"),
        "text": reading.text,
        "value": reading.value,
    }


def _open_state(setup: MeterSetup) -> dict[str, Any]:
    initial = setup.initial
    if initial and decode(initial.picture).shape[:2] != setup.picture(False).shape[:2]:
        initial = None
    wide_angle = initial.wide_angle if initial else False
    return {
        "unit": setup.unit,
        "digits": setup.digits,
        "decimals": setup.decimals,
        "lens": lens_params(),
        "initial": (
            {
                "wide_angle": initial.wide_angle,
                "rot90": initial.rot90,
                "fine_deg": initial.fine_deg,
                "crop": list(initial.crop),
                "corners": [list(pt) for pt in initial.corners],
                "digits": initial.digits,
                "decimals": initial.decimals,
            }
            if initial
            else None
        ),
        "photo": base64.b64encode(setup.photo_bytes(wide_angle)).decode(),
    }


def _run_sync(setup: MeterSetup, action: str, body: dict[str, Any]) -> dict[str, Any]:
    """Execute CPU-bound calibration actions in the executor."""
    match action:
        case "open":
            return _open_state(setup)
        case "image":
            jpg = setup.photo_bytes(IMAGE_SCHEMA(body)["wide_angle"])
            return {"photo": base64.b64encode(jpg).decode()}
        case "snap":
            data = SNAP_SCHEMA(body)
            snapped, changed = snap_quad(
                get_recognizer(),
                setup.picture(data["wide_angle"]),
                _corners(setup, data),
                data["digits"],
            )
            return {"snapped": changed, "corners": [list(pt) for pt in snapped]}
        case "recognize":
            data = RECOGNIZE_SCHEMA(body)
            if data["decimals"] >= data["digits"]:
                raise ValueError("Too many decimals")
            reading = setup.preview(
                data["wide_angle"],
                _corners(setup, data),
                data["digits"],
                data["decimals"],
            )
            return _reading_payload(reading)
        case "detect":
            data = DETECT_SCHEMA(body)
            found = detect_register(
                get_recognizer(),
                setup.picture(data["wide_angle"]),
                data["digits"],
                rot90=data["rot90"],
                fine_deg=data["fine_deg"],
                crop=_crop(data["crop"]),
            )
            if found is None:
                return {"found": False}
            return {"found": True, "corners": [list(pt) for pt in found]}
        case "save":
            data = SAVE_SCHEMA(body)
            if data["decimals"] >= data["digits"]:
                raise ValueError("Too many decimals")
            reading = setup.confirm(
                wide_angle=data["wide_angle"],
                rot90=data["rot90"],
                fine_deg=data["fine_deg"],
                crop=_crop(data["crop"]),
                corners=_corners(setup, data),
                digits=data["digits"],
                decimals=data["decimals"],
            )
            return {"saved": True, "reading": _reading_payload(reading)}
        case _:
            raise ValueError("Unknown action")


class MeterSetupView(HomeAssistantView):
    """Admin-only API for the two-step calibration page."""

    url = API_URL
    name = f"api:{DOMAIN}"

    @require_admin
    async def post(
        self, request: web.Request, flow_id: str, action: str
    ) -> web.Response:
        """Handle a calibration page action."""
        hass = request.app[KEY_HASS]
        setup = hass.data.get(DATA_SETUPS, {}).get(flow_id)
        if setup is None:
            return self.json_message("The dialog was closed", HTTPStatus.NOT_FOUND)
        body: dict[str, Any] = await request.json() if request.can_read_body else {}
        try:
            # A retake must not replace the photo while a preview is being computed.
            async with setup.lock:
                if setup.calibration is not None:
                    return self.json_message("Already confirmed", HTTPStatus.CONFLICT)
                if action in ("retake", "image", "recognize"):
                    setup.reading = None
                if action == "retake":
                    IMAGE_SCHEMA(body)
                    await setup.async_take_photo(hass)
                    action = "image"
                result = await hass.async_add_executor_job(
                    _run_sync, setup, action, body
                )
                if action == "save":
                    await hass.config_entries.flow.async_configure(flow_id, {})
        except (HomeAssistantError, ValueError, probatio.Invalid) as err:
            return self.json_message(str(err), HTTPStatus.BAD_REQUEST)
        return self.json(result)
