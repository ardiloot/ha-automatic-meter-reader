"""Photos of real meters, and where their digits are."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from custom_components.automatic_meter_reader.engine.geometry import Corners
from custom_components.automatic_meter_reader.engine.reader import Calibration


def photo(name: str) -> bytes:
    """Return a photo of a meter."""
    return (Path(__file__).parent / "photos" / f"{name}.jpg").read_bytes()


@dataclass(frozen=True, kw_only=True)
class RealMeter:
    """A meter with its digits marked, so that tests do not have to search for them."""

    photo: str
    corners: Corners  # On the photo with the lens correction
    reading: str  # The last wheel can be turning, so its digit is not certain
    digits: int = 8
    decimals: int = 3
    rot90: int = 0
    wide_angle: bool = False

    @property
    def marks(self) -> dict[str, Any]:
        """Return what the setup page sends to read the digits."""
        return {
            "wide_angle": self.wide_angle,
            "corners": self.corners,
            "digits": self.digits,
            "decimals": self.decimals,
        }

    @property
    def settings(self) -> dict[str, Any]:
        """Return what the setup page sends to save the meter."""
        crop = (0.0, 0.0, 1.0, 1.0)
        return {**self.marks, "rot90": self.rot90, "fine_deg": 0, "crop": crop}

    @property
    def calibration(self) -> Calibration:
        """Return the saved setup."""
        return Calibration(picture=photo(self.photo), **self.settings)


METERS = {
    "water_upright": RealMeter(
        photo="water_upright",
        corners=((166, 143), (590, 142), (590, 202), (166, 204)),
        reading="955.629",
        wide_angle=True,
    ),
    "water_two_ways": RealMeter(
        photo="water_two_ways",
        corners=((162, 153), (596, 155), (595, 214), (162, 213)),
        reading="941.690",
        wide_angle=True,
    ),
    "water_sideways": RealMeter(
        photo="water_sideways",
        corners=((482, 138), (483, 469), (435, 469), (434, 138)),
        reading="909.772",
        rot90=270,
        wide_angle=True,
    ),
    "water_itron": RealMeter(
        photo="water_itron",
        corners=((243, 278), (607, 250), (614, 333), (249, 361)),
        reading="4.09",
        digits=6,
        decimals=2,
    ),
    "water_badger": RealMeter(  # The 0 behind the wheels is printed, so this is in CCF
        photo="water_badger",
        corners=((306, 250), (642, 250), (642, 326), (306, 327)),
        reading="61.0",
        digits=5,
        decimals=1,
    ),
    "gas_dark": RealMeter(
        photo="gas_dark",
        corners=((462, 93), (464, 499), (415, 499), (417, 93)),
        reading="248.273",
        rot90=270,
        wide_angle=True,
    ),
    "gas_turning_1": RealMeter(
        photo="gas_turning_1",
        corners=((463, 94), (464, 490), (416, 490), (415, 94)),
        reading="252.133",
        rot90=270,
        wide_angle=True,
    ),
    "gas_turning_2": RealMeter(
        photo="gas_turning_2",
        corners=((462, 96), (463, 502), (412, 502), (416, 96)),
        reading="254.980",
        rot90=270,
        wide_angle=True,
    ),
    "gas_apator": RealMeter(
        photo="gas_apator",
        corners=((178, 289), (621, 283), (622, 342), (179, 347)),
        reading="2846.794",
    ),
    "electricity_pafal": RealMeter(
        photo="electricity_pafal",
        corners=((185, 325), (506, 331), (505, 383), (184, 376)),
        reading="9782.9",
        digits=7,
        decimals=1,
    ),
    # Two rows on one meter, for the night and the day
    "electricity_low": RealMeter(
        photo="electricity_landis_gyr",
        corners=((232, 108), (629, 114), (628, 193), (231, 187)),
        reading="76898",
        digits=5,
        decimals=0,
    ),
    "electricity_normal": RealMeter(
        photo="electricity_landis_gyr",
        corners=((223, 318), (625, 305), (628, 381), (225, 393)),
        reading="90312",
        digits=5,
        decimals=0,
    ),
}
