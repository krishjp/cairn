"""
Heights from the USGS's 3DEP files, downloaded once and read from disk. Each covers one
degree square with a height about every 30 m. Much faster than asking the service for
each trail, which is left for where there's no file.
"""

import math
import uuid
from contextlib import suppress
from functools import lru_cache
from pathlib import Path
from typing import Optional

import numpy as np
import requests
from PIL import Image

from app.services.osm_files import MAPS

FILE_URL = (
    "https://prd-tnm.s3.amazonaws.com/StagedProducts/Elevation/1/TIFF/current/"
    "{name}/USGS_1_{name}.tif"
)
HEADERS = {"User-Agent": "OmettoApp/1.0"}
FOLDER = MAPS / "dem"
TIMEOUT_SECONDS = 120
# GeoTIFF's tags for a cell's size, and where the grid's first corner is
CELL_SIZE_TAG = 33550
CORNER_TAG = 33922

# Names the USGS has no file for, so they're asked for once a run
_missing: set[str] = set()


def file_name(lon: float, lat: float) -> Optional[str]:
    """By the square's north-west corner. None outside the north and west."""
    if lon >= 0 or lat <= 0:
        return None
    return f"n{math.floor(lat) + 1:02d}w{-math.floor(lon):03d}"


def download(name: str) -> Optional[Path]:
    """The file for a square, downloaded if it isn't here. None if it can't be had."""
    path = FOLDER / f"{name}.tif"
    if path.exists():
        return path
    if name in _missing:
        return None
    # Its own name, as another import may be downloading the same file
    part = FOLDER / f"{name}.{uuid.uuid4().hex}.part"
    try:
        FOLDER.mkdir(parents=True, exist_ok=True)
        with requests.get(
            FILE_URL.format(name=name),
            headers=HEADERS,
            timeout=TIMEOUT_SECONDS,
            stream=True,
        ) as response:
            if response.status_code == 404:
                _missing.add(name)
                return None
            response.raise_for_status()
            print(f"Downloading elevation file {name}...", flush=True)
            with part.open("wb") as file:
                for chunk in response.iter_content(1 << 20):
                    file.write(chunk)
        part.replace(path)  # Never leaves half a file under the real name
    except (requests.RequestException, OSError) as e:
        with suppress(OSError):  # The service can still answer
            part.unlink(missing_ok=True)
        print(f"Couldn't download elevation file {name}: {e}", flush=True)
        return None
    return path


@lru_cache(maxsize=4)  # About 50 MB each
def _grid(path: Path):
    with Image.open(path) as image:
        width, height = image.tag_v2[CELL_SIZE_TAG][:2]
        column, row, _, lon, lat, _ = image.tag_v2[CORNER_TAG][:6]
        heights = np.asarray(image)
    return heights, lon - column * width, lat + row * height, width, height


def _height(lon: float, lat: float) -> Optional[float]:
    name = file_name(lon, lat)
    path = name and download(name)
    if not path:
        return None
    try:
        grid, west, north, width, height = _grid(path)
    except (OSError, KeyError, ValueError) as e:
        print(f"Couldn't read elevation file {path.name}: {e}", flush=True)
        return None
    # A cell's height is that of its middle, so this is between the four around
    x, y = (lon - west) / width - 0.5, (north - lat) / height - 0.5
    column, row = math.floor(x), math.floor(y)
    if not (0 <= row < grid.shape[0] - 1 and 0 <= column < grid.shape[1] - 1):
        return None
    around = grid[row : row + 2, column : column + 2].astype(float)
    # Cells without a height hold -999999. Also false for NaN
    if not ((around > -500) & (around < 9000)).all():
        return None
    right, down = x - column, y - row
    top, bottom = around @ [1 - right, right]
    return float(top * (1 - down) + bottom * down)


def heights(points: list) -> Optional[list[float]]:
    """At each (lon, lat). None unless the files have every one."""
    found = []
    for lon, lat in points:
        if (height := _height(lon, lat)) is None:
            return None
        found.append(height)
    return found
