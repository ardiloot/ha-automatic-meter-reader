"""Config flow for the Automatic Meter Reader integration."""

from typing import Any, override

import probatio

from homeassistant.components.camera import DOMAIN as CAMERA_DOMAIN
from homeassistant.components.http import current_request
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_UNIT_OF_MEASUREMENT, PERCENTAGE, UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import UnknownFlow
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.config_entry_oauth2_flow import HEADER_FRONTEND_BASE
from homeassistant.helpers.selector import (
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    Selector,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)
from homeassistant.setup import async_setup_component

from .const import (
    CONF_CALIBRATION,
    CONF_CAMERA,
    CONF_MAX_INCREASE_PER_HOUR,
    CONF_METER_TYPE,
    CONF_MIN_CONFIDENCE,
    CONF_SAVE_PHOTOS,
    CONF_TOTAL,
    CONF_UPDATE_INTERVAL,
    DEFAULT_MIN_CONFIDENCE,
    DOMAIN,
    METER_TYPES,
    update_interval_minutes,
)
from .coordinator import AutomaticMeterReaderConfigEntry
from .engine.reader import Calibration
from .meter_setup import DATA_SETUPS, MeterSetup
from .panel import PANEL_URL
from .store import async_load_calibration, calibration_store


def _select(
    options: list[str], translation_key: str | None = None
) -> Selector[SelectSelectorConfig]:
    config = SelectSelectorConfig(options=options, mode=SelectSelectorMode.DROPDOWN)
    if translation_key:
        config["translation_key"] = translation_key
    return SelectSelector(config)


UPDATE_INTERVAL_FIELD = probatio.All(
    NumberSelector(
        NumberSelectorConfig(
            min=0,
            max=1440,
            step=1,
            mode=NumberSelectorMode.BOX,
            unit_of_measurement=UnitOfTime.MINUTES,
        )
    ),
    probatio.Coerce(int),
)


METER_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_METER_TYPE, default="water"): _select(
            list(METER_TYPES), CONF_METER_TYPE
        ),
        probatio.Required(CONF_CAMERA): EntitySelector(
            EntitySelectorConfig(domain=CAMERA_DOMAIN)
        ),
    }
)


@callback
def _free_title(hass: HomeAssistant, title: str) -> str:
    """Return title, with a number if another meter already uses it."""
    taken = {entry.title for entry in hass.config_entries.async_entries(DOMAIN)}
    free, number = title, 2
    while free in taken:
        free, number = f"{title} {number}", number + 1
    return free


class AutomaticMeterReaderConfigFlow(ConfigFlow, domain=DOMAIN):
    """Native Home Assistant setup flow leading to the two-step calibration page."""

    def __init__(self) -> None:
        """Initialize the flow."""
        self._data: dict[str, Any] = {}
        self._current: Calibration | None = None

    @staticmethod
    @callback
    @override
    def async_get_options_flow(
        config_entry: AutomaticMeterReaderConfigEntry,
    ) -> AutomaticMeterReaderOptionsFlow:
        """Return the options flow."""
        return AutomaticMeterReaderOptionsFlow()

    @callback
    @override
    def async_remove(self) -> None:
        """Drop the temporary calibration session when the flow ends."""
        self.hass.data.get(DATA_SETUPS, {}).pop(self.flow_id, None)

    @property
    def _setup(self) -> MeterSetup:
        return self.hass.data[DATA_SETUPS][self.flow_id]

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose utility type and camera."""
        if user_input is not None:
            self._data = dict(user_input)
            return await self.async_step_unit()
        cameras = self.hass.states.async_entity_ids(CAMERA_DOMAIN)
        if not cameras:
            return self.async_abort(reason="no_camera")
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                METER_SCHEMA, {CONF_CAMERA: cameras[0]} if len(cameras) == 1 else {}
            ),
            last_step=False,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Repeat setup for an existing meter without changing it until confirmed."""
        entry = self._get_reconfigure_entry()
        self._current = await async_load_calibration(self.hass, entry.entry_id)
        if user_input is not None:
            self._data = {
                **entry.data,
                **user_input,
                CONF_UPDATE_INTERVAL: update_interval_minutes(
                    entry.data, entry.options
                ),
            }
            if user_input[CONF_CAMERA] != entry.data[CONF_CAMERA]:
                self._current = None  # old camera geometry does not apply to a new one
            # A repair has all the answers already, it only needs new marks
            known = CONF_UNIT_OF_MEASUREMENT in user_input
            return await self.async_step_unit(self._data if known else None)
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(METER_SCHEMA, entry.data),
            last_step=False,
        )

    async def async_step_unit(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose unit and automatic reading schedule, then capture a fresh snapshot."""
        meter_type = METER_TYPES[self._data[CONF_METER_TYPE]]
        errors: dict[str, str] = {}
        if user_input is not None:
            self._data |= user_input
            setup = MeterSetup(
                camera=self._data[CONF_CAMERA],
                meter_type=self._data[CONF_METER_TYPE],
                unit=self._data[CONF_UNIT_OF_MEASUREMENT],
                digits=self._current.digits if self._current else meter_type.digits,
                decimals=(
                    self._current.decimals if self._current else meter_type.decimals
                ),
                initial=self._current,
            )
            try:
                await setup.async_take_photo(self.hass)
            except HomeAssistantError, ValueError:
                errors = {"base": "cannot_connect"}
            else:
                await async_setup_component(self.hass, DOMAIN, {})
                self.hass.data.setdefault(DATA_SETUPS, {})[self.flow_id] = setup
                return await self.async_step_calibrate()

        unit = self._data.get(CONF_UNIT_OF_MEASUREMENT)
        schema = probatio.Schema(
            {
                probatio.Required(
                    CONF_UNIT_OF_MEASUREMENT,
                    default=unit if unit in meter_type.units else meter_type.units[0],
                ): _select(list(meter_type.units)),
                probatio.Required(
                    CONF_UPDATE_INTERVAL,
                    default=update_interval_minutes(self._data),
                ): UPDATE_INTERVAL_FIELD,
            }
        )
        return self.async_show_form(
            step_id="unit", data_schema=schema, errors=errors, last_step=False
        )

    async def async_step_calibrate(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Open the two-step calibration page; resumes once saved there."""
        if user_input is not None and self._setup.calibration is not None:
            return self.async_external_step_done(next_step_id="finish")
        request = current_request.get()
        base = request.headers.get(HEADER_FRONTEND_BASE, "") if request else ""
        return self.async_external_step(
            step_id="calibrate", url=f"{base}/{PANEL_URL}/{self.flow_id}"
        )

    async def async_step_finish(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Create or update the meter entry after explicit confirmation."""
        # Both the dialog and the calibration page can finish, but only once
        if (setup := self.hass.data[DATA_SETUPS].pop(self.flow_id, None)) is None:
            raise UnknownFlow
        assert setup.calibration is not None
        assert setup.reading is not None
        base_data = {
            CONF_CAMERA: setup.camera,
            CONF_METER_TYPE: setup.meter_type,
            CONF_UNIT_OF_MEASUREMENT: setup.unit,
            CONF_UPDATE_INTERVAL: update_interval_minutes(self._data),
            CONF_TOTAL: setup.reading.value,
        }
        if self.source != SOURCE_RECONFIGURE:
            title = METER_TYPES[setup.meter_type].name
            return self.async_create_entry(
                title=_free_title(self.hass, title),
                data={**base_data, CONF_CALIBRATION: setup.calibration.as_dict()},
            )
        entry = self._get_reconfigure_entry()
        await calibration_store(self.hass, entry.entry_id).async_save(
            setup.calibration.as_dict()
        )
        options = dict(entry.options)
        options.pop(CONF_UPDATE_INTERVAL, None)
        if any(
            entry.data[key] != base_data[key]
            for key in (CONF_METER_TYPE, CONF_UNIT_OF_MEASUREMENT)
        ):
            options.pop(CONF_MAX_INCREASE_PER_HOUR, None)
        update = (
            self.async_update_and_abort
            if entry.state is ConfigEntryState.LOADED
            else self.async_update_reload_and_abort
        )
        return update(entry, data=base_data, options=options)


class AutomaticMeterReaderOptionsFlow(OptionsFlow):
    """Reading schedule, filter thresholds, and photo archive of a meter."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the options form."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        data = self.config_entry.data
        unit = data[CONF_UNIT_OF_MEASUREMENT]
        schema = probatio.Schema(
            {
                probatio.Required(
                    CONF_UPDATE_INTERVAL,
                    default=update_interval_minutes(data),
                ): UPDATE_INTERVAL_FIELD,
                probatio.Required(
                    CONF_MIN_CONFIDENCE, default=DEFAULT_MIN_CONFIDENCE
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=50,
                        max=99,
                        step=1,
                        mode=NumberSelectorMode.SLIDER,
                        unit_of_measurement=PERCENTAGE,
                    )
                ),
                probatio.Required(
                    CONF_MAX_INCREASE_PER_HOUR,
                    default=METER_TYPES[data[CONF_METER_TYPE]].max_increase_per_hour(
                        unit
                    ),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=0.001,
                        step="any",
                        mode=NumberSelectorMode.BOX,
                        unit_of_measurement=f"{unit}/h",
                    )
                ),
                probatio.Required(CONF_SAVE_PHOTOS, default=False): bool,
            }
        )
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                schema, self.config_entry.options
            ),
        )
