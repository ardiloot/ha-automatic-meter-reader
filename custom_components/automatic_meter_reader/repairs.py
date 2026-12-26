"""Repairs for the Automatic Meter Reader integration."""

from base64 import b64encode
from typing import Any

import numpy as np
from PIL import Image

from homeassistant.components.repairs import FlowType, RepairsFlow, RepairsFlowResult
from homeassistant.config_entries import SOURCE_RECONFIGURE
from homeassistant.const import CONF_UNIT_OF_MEASUREMENT
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from .const import CONF_CAMERA, CONF_TOTAL, DOMAIN
from .coordinator import AutomaticMeterReaderConfigEntry
from .engine.picture import decode, encode
from .engine.reader import Reading

# Status of the last reading: what to explain, and what can help
STEPS = {
    "rejected_alignment": ("not_found", ["read_again", "mark"]),
    "rejected_low_confidence": ("unclear", ["read_again", "options", "mark"]),
    "indeterminate_digit": ("unclear", ["read_again", "options", "mark"]),
    "rejected_jump": ("unlikely", ["accept", "read_again", "mark"]),
    "rejected_regression": ("unlikely", ["accept", "read_again", "mark"]),
}


def _picture_url(picture: bytes) -> str:
    """Return the picture for the dialog, with room for the actions below it."""
    image = Image.fromarray(decode(picture))
    image.thumbnail((900, 360))
    data = b64encode(encode(np.asarray(image))).decode()
    return f"data:image/jpeg;base64,{data}"


class UnreadMeterFlow(RepairsFlow):
    """Help with a meter that has not been read for a day."""

    def __init__(self, entry: AutomaticMeterReaderConfigEntry) -> None:
        """Initialize the flow."""
        self._entry = entry
        self._reading: Reading | None = None

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        """Show why the last reading was not used."""
        issue = ir.async_get(self.hass).async_get_issue(DOMAIN, self.issue_id)
        if issue is None or issue.data is None:
            return self.async_create_entry(data={})  # It was read in the meantime
        step, actions = STEPS.get(
            str(issue.data["status"]), ("no_photo", ["read_again", "camera"])
        )
        camera = self.hass.states.get(self._entry.data[CONF_CAMERA])
        placeholders = {
            "camera": camera.name if camera else self._entry.data[CONF_CAMERA]
        }
        coordinator = self._entry.runtime_data
        self._reading = reading = coordinator.data_or_none
        if reading:
            decimals = coordinator.calibration.decimals
            placeholders |= {
                "picture": await self.hass.async_add_executor_job(
                    _picture_url, reading.picture
                ),
                "reading": f"{reading.value or 0:.{decimals}f}",
                "total": f"{issue.data['total'] or 0:.{decimals}f}",
                "unit": self._entry.data[CONF_UNIT_OF_MEASUREMENT],
            }
        return self.async_show_menu(
            step_id=step,
            menu_options=[*actions, "ignore"],
            description_placeholders=placeholders,
        )

    # Every step that is shown needs a method
    async_step_no_photo = async_step_not_found = async_step_init
    async_step_unclear = async_step_unlikely = async_step_init

    async def async_step_read_again(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        """Check whether it works now."""
        await self._entry.runtime_data.async_refresh()
        return await self.async_step_init()

    async def async_step_accept(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        """Continue from the number that was shown."""
        assert self._reading is not None
        self.hass.config_entries.async_update_entry(
            self._entry, data={**self._entry.data, CONF_TOTAL: self._reading.value}
        )
        return self.async_create_entry(data={})

    async def async_step_options(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        """Open the options of the meter."""
        flow = await self.hass.config_entries.options.async_init(self._entry.entry_id)
        return self.async_abort(
            reason="opened", next_flow=(FlowType.OPTIONS_FLOW, flow["flow_id"])
        )

    async def async_step_mark(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        """Mark the digits again, without asking what is known already."""
        return await self._open_setup(dict(self._entry.data))

    async def async_step_camera(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        """Choose another camera."""
        return await self._open_setup(None)

    async def _open_setup(self, data: dict[str, Any] | None) -> RepairsFlowResult:
        flow = await self.hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": SOURCE_RECONFIGURE, "entry_id": self._entry.entry_id},
            data=data,
        )
        return self.async_abort(
            reason="opened", next_flow=(FlowType.CONFIG_FLOW, flow["flow_id"])
        )

    async def async_step_ignore(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        """Hide the notice until the meter was read again."""
        ir.async_ignore_issue(self.hass, DOMAIN, self.issue_id, True)
        return self.async_abort(reason="ignored")


async def async_create_fix_flow(
    hass: HomeAssistant, issue_id: str, data: dict[str, Any] | None
) -> RepairsFlow:
    """Return the dialog that opens from a notice."""
    assert data is not None
    return UnreadMeterFlow(hass.config_entries.async_get_known_entry(data["entry_id"]))
