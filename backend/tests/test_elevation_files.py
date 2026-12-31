"""Heights from the USGS's files, with a small one made up."""

from pathlib import Path

import numpy as np
import pytest
import requests
from PIL import Image, TiffImagePlugin

from app.services import elevation_files

# Taken before the fixture that keeps other tests from downloading
DOWNLOAD = elevation_files.download
CELL = 0.01


def write(folder, name, west, north, heights):
    tags = TiffImagePlugin.ImageFileDirectory_v2()
    for tag, value in (
        (elevation_files.CELL_SIZE_TAG, (CELL, CELL, 0.0)),
        (elevation_files.CORNER_TAG, (0.0, 0.0, 0.0, west, north, 0.0)),
    ):
        tags[tag] = value
        tags.tagtype[tag] = 12  # Double
    folder.mkdir(parents=True, exist_ok=True)
    image = Image.fromarray(np.array(heights, dtype=np.float32))
    image.save(folder / f"{name}.tif", tiffinfo=tags)


@pytest.fixture(autouse=True)
def files(monkeypatch):
    """A file whose heights rise 10 m a cell to the east and 100 m to the south."""
    elevation_files._grid.cache_clear()
    elevation_files._missing.clear()
    monkeypatch.setattr(elevation_files, "download", DOWNLOAD)
    heights = [[100 * row + 10 * column for column in range(4)] for row in range(4)]
    heights[3][3] = -999999
    write(elevation_files.FOLDER, "n41w101", -101, 41, heights)


def middle(column, row):
    return -101 + (column + 0.5) * CELL, 41 - (row + 0.5) * CELL


def test_names_are_of_the_north_west_corner():
    assert elevation_files.file_name(-122.5, 37.8) == "n38w123"
    assert elevation_files.file_name(10.0, 46.0) is None


def test_a_height_is_between_the_cells_around():
    found = elevation_files.heights([middle(1, 1), middle(1.5, 0.5)])
    assert found == pytest.approx([110.0, 65.0])


def test_a_cell_without_a_height_means_no_answer():
    assert elevation_files.heights([middle(1, 1), middle(2.5, 2.5)]) is None


def test_a_square_without_a_file_is_asked_for_once(monkeypatch):
    asked = []

    class NotThere:
        status_code = 404

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

    def get(url, **_):
        asked.append(url)
        return NotThere()

    monkeypatch.setattr(requests, "get", get)
    assert elevation_files.heights([(-90.5, 40.5)]) is None
    assert elevation_files.heights([(-90.5, 40.5)]) is None
    assert len(asked) == 1


def test_a_failed_download_leaves_nothing_behind(monkeypatch):
    def get(url, **_):
        raise requests.ConnectionError("no network")

    monkeypatch.setattr(requests, "get", get)
    assert elevation_files.heights([(-90.5, 40.5)]) is None
    assert [p.name for p in elevation_files.FOLDER.iterdir()] == ["n41w101.tif"]


class Answer:
    """A download in two halves, with something happening between them."""

    status_code = 200

    def __init__(self, content, between=lambda: None):
        self.content, self.between = content, between

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def raise_for_status(self):
        pass

    def iter_content(self, _):
        half = len(self.content) // 2
        yield self.content[:half]
        self.between()
        yield self.content[half:]


def test_two_downloads_of_a_file_at_once_dont_mix(monkeypatch):
    seen = []

    def other_import():
        monkeypatch.setattr(requests, "get", lambda *_, **__: Answer(b"abcdef"))
        seen.append(elevation_files.download("n41w091").read_bytes())

    monkeypatch.setattr(
        requests, "get", lambda *_, **__: Answer(b"abcdef", other_import)
    )
    path = elevation_files.download("n41w091")
    assert seen == [b"abcdef"]
    assert path.read_bytes() == b"abcdef"
    assert not list(elevation_files.FOLDER.glob("*.part"))


def test_a_folder_that_cant_be_cleaned_up_means_no_answer(monkeypatch):
    def fails(*_, **__):
        raise PermissionError("read-only")

    monkeypatch.setattr(requests, "get", fails)
    monkeypatch.setattr(Path, "unlink", fails)
    assert elevation_files.heights([(-90.5, 40.5)]) is None
