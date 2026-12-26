"""Archive of the camera photos, with one zip file per day."""

from datetime import datetime
from pathlib import Path
import shutil
from zipfile import ZipFile


def save_photo(folder: Path, photo: bytes, taken_at: datetime) -> None:
    """Save a photo in the folder of its day, and pack the days before."""
    today = folder / f"{folder.name}_{taken_at:%Y%m%d}"
    today.mkdir(parents=True, exist_ok=True)
    (today / f"{today.name}_{taken_at:%H%M%S}.jpg").write_bytes(photo)
    for day in folder.glob(f"{folder.name}_*/"):
        if day != today:
            _pack(day)


def _pack(day: Path) -> None:
    # Not strict, because without a clock a photo can be from 1970
    with ZipFile(f"{day}.zip", "a", strict_timestamps=False) as archive:
        # Some can be in it already, when this was interrupted before
        packed = archive.namelist()
        for photo in sorted(day.iterdir()):
            if photo.name not in packed:
                archive.write(photo, photo.name)
    shutil.rmtree(day)
