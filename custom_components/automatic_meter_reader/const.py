"""Constants for the Automatic Meter Reader integration."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
import logging
from typing import Any, Final

from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.const import Platform, UnitOfEnergy, UnitOfVolume
from homeassistant.util.unit_conversion import (
    BaseUnitConverter,
    EnergyConverter,
    VolumeConverter,
)

from .engine.recognizer import READABLE

DOMAIN: Final = "automatic_meter_reader"
LOGGER = logging.getLogger(__package__)
PLATFORMS: Final = [Platform.BUTTON, Platform.IMAGE, Platform.SENSOR]
HELP_URL: Final = (
    "https://github.com/ardiloot/ha-automatic-meter-reader#when-it-does-not-work"
)

# Meters turn slowly and every reading fires a flash, so there is no need to hurry.
DEFAULT_UPDATE_INTERVAL: Final = 10  # minutes; 0 turns off automatic readings
RETRY_AFTER: Final = 60
CAPTURE_TIMEOUT: Final = 15
UNREAD_LIMIT: Final = timedelta(days=1)

CONF_CAMERA: Final = "camera"
CONF_METER_TYPE: Final = "meter_type"
CONF_UPDATE_INTERVAL: Final = "update_interval"
CONF_CALIBRATION: Final = "calibration"
CONF_TOTAL: Final = "total"

CONF_MIN_CONFIDENCE: Final = "min_confidence"
CONF_MAX_INCREASE_PER_HOUR: Final = "max_increase_per_hour"
CONF_SAVE_PHOTOS: Final = "save_photos"

DEFAULT_MIN_CONFIDENCE: Final = round(READABLE * 100)


def update_interval_minutes(
    data: Mapping[str, Any], options: Mapping[str, Any] = {}
) -> int:
    """Return configured update interval in minutes (0 disables polling)."""
    return int(
        options.get(
            CONF_UPDATE_INTERVAL,
            data.get(CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL),
        )
    )


@dataclass(frozen=True, kw_only=True)
class MeterType:
    """What the utility means for the units, the counter, and plausible use."""

    name: str
    device_class: SensorDeviceClass
    units: tuple[str, ...]
    digits: int
    decimals: int
    max_per_hour: float
    converter: type[BaseUnitConverter]

    def max_increase_per_hour(self, unit: str) -> float:
        """Return the most a household plausibly uses per hour, in the given unit."""
        value = self.converter.convert(self.max_per_hour, self.units[0], unit)
        return float(f"{value:.3g}")


METER_TYPES: Final[dict[str, MeterType]] = {
    "water": MeterType(
        name="Water meter",
        device_class=SensorDeviceClass.WATER,
        units=(
            UnitOfVolume.CUBIC_METERS,
            UnitOfVolume.LITERS,
            UnitOfVolume.GALLONS,
            UnitOfVolume.CUBIC_FEET,
            UnitOfVolume.CENTUM_CUBIC_FEET,
        ),
        digits=8,
        decimals=3,
        max_per_hour=5,
        converter=VolumeConverter,
    ),
    "gas": MeterType(
        name="Gas meter",
        device_class=SensorDeviceClass.GAS,
        units=(
            UnitOfVolume.CUBIC_METERS,
            UnitOfVolume.CUBIC_FEET,
            UnitOfVolume.CENTUM_CUBIC_FEET,
        ),
        digits=8,
        decimals=3,
        max_per_hour=10,
        converter=VolumeConverter,
    ),
    "electricity": MeterType(
        name="Electricity meter",
        device_class=SensorDeviceClass.ENERGY,
        units=(
            UnitOfEnergy.KILO_WATT_HOUR,
            UnitOfEnergy.MEGA_WATT_HOUR,
            UnitOfEnergy.WATT_HOUR,
        ),
        digits=7,
        decimals=1,
        max_per_hour=50,
        converter=EnergyConverter,
    ),
}
