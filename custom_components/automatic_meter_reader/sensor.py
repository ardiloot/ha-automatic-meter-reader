"""Sensors for the Automatic Meter Reader integration."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, override

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorEntity,
    SensorExtraStoredData,
    SensorStateClass,
)
from homeassistant.const import CONF_UNIT_OF_MEASUREMENT, PERCENTAGE, EntityCategory
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.util import dt as dt_util

from .const import (
    CONF_MAX_INCREASE_PER_HOUR,
    CONF_METER_TYPE,
    DOMAIN,
    LOGGER,
    METER_TYPES,
    UNREAD_LIMIT,
)
from .coordinator import (
    AutomaticMeterReaderConfigEntry,
    AutomaticMeterReaderCoordinator,
)
from .engine.filter import ReadingFilter
from .entity import MeterEntity

# The coordinator reads the meter, so updates need no limit
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AutomaticMeterReaderConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors of a meter."""
    coordinator = entry.runtime_data
    async_add_entities(
        [MeterTotalSensor(coordinator), MeterConfidenceSensor(coordinator)]
    )


@dataclass
class _TotalData(SensorExtraStoredData):
    """Keep what the filter needs to go on after a restart."""

    last_valid_reading: datetime | None
    jump: tuple[float, datetime] | None

    @override
    def as_dict(self) -> dict[str, Any]:
        data = super().as_dict()
        if self.last_valid_reading:
            data["last_valid_reading"] = self.last_valid_reading.isoformat()
        if self.jump:
            data["jump"] = self.jump[0], self.jump[1].isoformat()
        return data


class MeterTotalSensor(MeterEntity, RestoreSensor):
    """The total on the counter of the meter."""

    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _unrecorded_attributes = frozenset(
        {
            "raw_measurement",
            "digit_confidences",
            "last_capture",
            "last_valid_reading",
        }
    )

    def __init__(self, coordinator: AutomaticMeterReaderCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, "total")
        entry, decimals = coordinator.config_entry, coordinator.calibration.decimals
        meter_type = METER_TYPES[entry.data[CONF_METER_TYPE]]
        unit = entry.data[CONF_UNIT_OF_MEASUREMENT]
        self._attr_device_class = meter_type.device_class
        self._attr_native_unit_of_measurement = unit
        self._attr_suggested_display_precision = decimals
        self._filter = ReadingFilter(
            min_confidence=coordinator.min_confidence,
            max_increase_per_hour=entry.options.get(CONF_MAX_INCREASE_PER_HOUR)
            or meter_type.max_increase_per_hour(unit),
            decimals=decimals,
        )
        self._accepted_at: datetime | None = None
        self._status = "no_photo"
        self._issue_id = f"unread_{entry.entry_id}"
        self._cancel_deadline: CALLBACK_TYPE | None = None

    @property
    @override
    def extra_restore_state_data(self) -> _TotalData:
        """Restore the total and its age together."""
        return _TotalData(
            self.native_value,
            self.native_unit_of_measurement,
            self._accepted_at,
            self._filter.jump,
        )

    @override
    async def async_added_to_hass(self) -> None:
        """Continue from the last total, or from what was confirmed in the dialog."""
        await super().async_added_to_hass()
        self.async_on_remove(self._clear_notice)
        extra = await self.async_get_last_extra_data()
        data = extra.as_dict() if extra else {}
        last = SensorExtraStoredData.from_dict(data)
        if (
            last is not None
            and isinstance(last.native_value, (int, float))
            and last.native_unit_of_measurement == self.native_unit_of_measurement
        ):
            timestamp = data.get("last_valid_reading")
            if isinstance(timestamp, str) and (
                parsed := dt_util.parse_datetime(timestamp)
            ):
                self._accepted_at = dt_util.as_utc(parsed)
            self._filter.set(float(last.native_value), self._accepted_at)
            if (
                isinstance(jump := data.get("jump"), (list, tuple))
                and len(jump) == 2
                and isinstance(jump[0], (int, float))
                and isinstance(jump[1], str)
                and (jump_at := dt_util.parse_datetime(jump[1]))
            ):
                self._filter.jump = float(jump[0]), dt_util.as_utc(jump_at)
        if self.coordinator.confirmed_total is not None:
            self._accepted_at = now = dt_util.utcnow()
            # The photo in the dialog can be a while old
            self._filter.confirm(
                self.coordinator.confirmed_total, now - timedelta(hours=1)
            )
            # Only once. The sensor is added again when its entity ID changes.
            self.coordinator.confirmed_total = None
        self._attr_native_value = self._filter.value
        self._evaluate()

    @callback
    @override
    def _handle_coordinator_update(self) -> None:
        """Handle a new reading."""
        self._evaluate()
        super()._handle_coordinator_update()

    def _evaluate(self) -> None:
        """Take over the last reading, or keep the total when it cannot be right."""
        reading, taken_at = self.coordinator.data_or_none, self.coordinator.taken_at
        if not self.coordinator.last_update_success or not reading or not taken_at:
            self._update_notice("no_photo")
            return
        status = "rejected_photo"
        if self.coordinator.new_photo:
            status = self._filter.evaluate(reading, taken_at)
        if status == "accepted":
            self._accepted_at = taken_at
        LOGGER.debug("%s: read %s, %s", self.coordinator.name, reading.text, status)
        self._update_notice(status)
        accepted_at = self._accepted_at
        self._attr_native_value = self._filter.value
        self._attr_extra_state_attributes = {
            "filter_status": status,
            "raw_measurement": reading.text,
            "digit_confidences": [round(c * 100, 1) for c in reading.confidences],
            "last_capture": taken_at.isoformat(),
            "last_valid_reading": accepted_at.isoformat() if accepted_at else None,
        }

    def _clear_notice(self) -> None:
        if self._cancel_deadline:
            self._cancel_deadline()
            self._cancel_deadline = None
        ir.async_delete_issue(self.hass, DOMAIN, self._issue_id)

    def _update_notice(self, status: str) -> None:
        self._status = status
        interval = self.coordinator.update_interval
        if (
            status == "accepted"
            or interval is None
            or self.coordinator.config_entry.pref_disable_polling
        ):
            self._clear_notice()
            return
        now = dt_util.utcnow()
        # One bad reading is no problem, also when there is only one per day
        deadline = (self._accepted_at or now) + max(UNREAD_LIMIT, 2.5 * interval)
        if deadline <= now:
            self._notify_unread(now)
        elif not self._cancel_deadline:
            # Consecutive camera failures do not trigger coordinator listeners.
            self._cancel_deadline = async_track_point_in_utc_time(
                self.hass, self._notify_unread, deadline
            )

    @callback
    def _notify_unread(self, _now: datetime) -> None:
        entry = self.coordinator.config_entry
        # The entry keeps its title when you rename the device
        renamed = self.device_entry.name_by_user if self.device_entry else None
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            self._issue_id,
            config_entry_id=entry.entry_id,
            data={
                "entry_id": entry.entry_id,
                "status": self._status,
                "total": self._filter.value,
            },
            is_fixable=True,
            severity=ir.IssueSeverity.WARNING,
            translation_key="unread",
            translation_placeholders={"meter": renamed or entry.title},
        )


class MeterConfidenceSensor(MeterEntity, SensorEntity):
    """Lowest digit confidence of the last reading."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 0
    _unrecorded_attributes = frozenset({"digit_confidences"})

    def __init__(self, coordinator: AutomaticMeterReaderCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, "confidence")
        self._refresh()

    @callback
    @override
    def _handle_coordinator_update(self) -> None:
        """Handle a new reading."""
        self._refresh()
        super()._handle_coordinator_update()

    def _refresh(self) -> None:
        """Update confidence values from the latest reading."""
        reading = self.coordinator.data_or_none
        self._attr_native_value = (
            round(reading.confidence * 100, 1) if reading else None
        )
        self._attr_extra_state_attributes = (
            {"digit_confidences": [round(c * 100, 1) for c in reading.confidences]}
            if reading
            else {}
        )
