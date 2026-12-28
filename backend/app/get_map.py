"""
Downloads OpenStreetMap's data for a state or country from Geofabrik, for imports to read
instead of asking a public server that is often busy. Run it again for newer data.
"""

import argparse
import hashlib
import shutil
import sys
from pathlib import Path

import requests

from app.services.osm_files import (
    MAP_SUFFIX,
    MAPS,
    OUTLINE_SUFFIX,
    MapFileError,
    keep_what_is_used,
    map_date,
    read_outline,
)

SERVER = "https://download.geofabrik.de"
HEADERS = {"User-Agent": "Ometto-Project/1.0"}


def _get(url: str, stream: bool = False) -> requests.Response:
    response = requests.get(url, headers=HEADERS, stream=stream, timeout=60)
    response.raise_for_status()
    return response


def get_map(region: str, folder: Path = MAPS) -> Path:
    """
    Downloads a region, such as north-america/us/california, and keeps the part that
    imports use. An older file stays until the new one is ready.
    """
    folder.mkdir(parents=True, exist_ok=True)
    name = region.replace("/", "-")
    downloaded = folder / f"{name}.download{MAP_SUFFIX}"
    filtered = folder / f"{name}.new{MAP_SUFFIX}"
    outline = folder / f"{name}.new{OUTLINE_SUFFIX}.part"
    try:
        latest = f"{SERVER}/{region}-latest{MAP_SUFFIX}"
        expected = _get(f"{latest}.md5").text.split()[0]
        outline.write_text(_get(f"{SERVER}/{region}{OUTLINE_SUFFIX}").text)
        read_outline(outline)
        with _get(latest, stream=True) as response:
            size = int(response.headers.get("Content-Length", 0))
            # The part that is kept can be about half as big
            if shutil.disk_usage(folder).free < 2 * size:
                raise MapFileError(f"This needs {2 * size / 1e9:.1f} GB of free space.")
            print(f"Downloading {size / 1e6:.0f} MB...", flush=True)
            checksum = hashlib.md5(usedforsecurity=False)
            with downloaded.open("wb") as file:
                for chunk in response.iter_content(1 << 20):
                    file.write(chunk)
                    checksum.update(chunk)
        if checksum.hexdigest() != expected:
            raise MapFileError("The download is damaged, or a newer one just came out.")
        print("Keeping what imports use...", flush=True)
        keep_what_is_used(downloaded, filtered)
        filtered.replace(folder / f"{name}{MAP_SUFFIX}")
        outline.replace(folder / f"{name}{OUTLINE_SUFFIX}")
    finally:
        for path in (downloaded, filtered, outline):
            path.unlink(missing_ok=True)
    return folder / f"{name}{MAP_SUFFIX}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "region", help="As in Geofabrik's addresses: north-america/us/california"
    )
    region = parser.parse_args().region.strip("/")
    try:
        path = get_map(region)
    except (MapFileError, requests.RequestException) as e:
        sys.exit(f"{e} Nothing was changed.")
    at = map_date(path)
    print(
        f"Done: {path.stat().st_size / 1e6:.0f} MB"
        + (f", from {at:%B %d, %Y}" if at else "")
    )


if __name__ == "__main__":
    main()
