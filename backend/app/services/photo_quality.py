"""
How good a photo would be at the top of a trail's page, from 0 to 1, worked out on
the server from its pixels, the same every time. Outdoor scenery that is sharp, well
lit, wide and colourful does well. Faces do badly, as the page is about the trail.

The models are in backend/vision, with where each is from.
"""

import io
import threading
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

_VISION = Path(__file__).resolve().parents[2] / "vision"
# Kinds of place, as Places365 names them, that a hiker goes to see
_NATURE = frozenset(
    """
    badlands bamboo_forest beach butte canyon cliff coast corn_field creek crevasse
    desert/sand desert/vegetation desert_road field/cultivated field/wild field_road
    forest/broadleaf forest_path forest_road glacier grotto hot_spring ice_floe iceberg
    islet lagoon lake/natural marsh mountain mountain_path mountain_snowy ocean orchard
    pasture pond rainforest river rock_arch sky snowfield swamp swimming_hole tree_farm
    tundra valley vineyard volcano waterfall wave
    """.split()
)
# A face this wide, as a share of the picture, makes it a portrait; less, a person in it
_PORTRAIT_FACE = 0.12
_SMALL_FACE = 0.04

# One core: uploads are already limited to two at a time
cv2.setNumThreads(1)
# A network holds its own working memory, so only one photo goes through at a time
_one_at_a_time = threading.Lock()


@lru_cache(maxsize=1)
def _models():
    """Loaded for the first photo, as most of the server never needs them."""
    places = cv2.dnn.readNetFromONNX(str(_VISION / "places365.onnx"))
    looks = cv2.dnn.readNetFromONNX(str(_VISION / "nima.onnx"))
    lines = (_VISION / "categories_places365.txt").read_text().split("\n")
    # Each line is like "/m/mountain_path 233"
    names = [line.split()[0][3:] for line in lines if line]
    return places, looks, [i for i, name in enumerate(names) if name in _NATURE]


def scenery(image: Image.Image) -> float:
    """How likely it is a picture of somewhere outdoors and natural."""
    places, _, nature = _models()
    scale = 256 / min(image.size)
    size = [max(224, round(side * scale)) for side in image.size]
    pixels = np.array(image.resize(size, Image.BILINEAR))
    top, left = (pixels.shape[0] - 224) // 2, (pixels.shape[1] - 224) // 2
    middle = pixels[top : top + 224, left : left + 224] / 255.0
    middle = (middle - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]
    places.setInput(middle.transpose(2, 0, 1)[None].astype(np.float32))
    return float(places.forward()[0][nature].sum())


def looks(image: Image.Image) -> float:
    """How people would rate it as a photograph, from 0 to 1."""
    _, model, _ = _models()
    pixels = np.array(image.resize((224, 224), Image.NEAREST), np.float32) / 127.5 - 1
    model.setInput(pixels.transpose(2, 0, 1)[None])
    rating = float((model.forward()[0] * np.arange(1, 11)).sum())
    # Nearly every photo is rated between 3.5 and 6.5 out of 10
    return min(max((rating - 3.5) / 3.0, 0.0), 1.0)


def widest_face(image: Image.Image) -> float:
    """The width of the largest face, as a share of the picture's. 0 with none."""
    small = image.copy()
    small.thumbnail((640, 640))
    detector = cv2.FaceDetectorYN.create(
        str(_VISION / "face_detection_yunet_2023mar.onnx"), "", small.size, 0.8
    )
    _, faces = detector.detect(cv2.cvtColor(np.array(small), cv2.COLOR_RGB2BGR))
    return 0.0 if faces is None else float(max(f[2] for f in faces) / small.width)


def basics(image: Image.Image) -> float:
    """Sharp, well lit, wide and big."""
    width, height = image.size
    gray = image.convert("L")
    # Measured at one size, so that a big photo and a small one compare
    gray.thumbnail((640, 2560))
    pixels = np.array(gray)
    sharp = min(cv2.Laplacian(pixels, cv2.CV_64F).var() / 300.0, 1.0)
    # Middling brightness, with little of it pure black or pure white
    mean = float(pixels.mean())
    clipped = float(((pixels < 8) | (pixels > 247)).mean())
    lit = max(1.0 - abs(mean - 120.0) / 120.0, 0.0) * max(1.0 - 2 * clipped, 0.0)
    # The top of a page is wide, and trims a tall photo hard
    wide = 1.0 if width >= height * 1.2 else 0.7 if width >= height else 0.4
    big = min(width / 1200.0, 1.0)
    return float(0.35 * sharp + 0.25 * lit + 0.25 * wide + 0.15 * big)


def colour(image: Image.Image) -> float:
    """How colourful it is, so that a washed out or grey one does worse."""
    pixels = np.array(image.resize((320, 320)), np.float32)
    red, green, blue = pixels[..., 0], pixels[..., 1], pixels[..., 2]
    rg, yb = red - green, (red + green) / 2 - blue
    # Hasler and Süsstrunk's measure, about 60 and up for a vivid picture
    spread = np.hypot(rg.std(), yb.std()) + 0.3 * np.hypot(rg.mean(), yb.mean())
    return min(float(spread) / 60.0, 1.0)


def quality(jpeg: bytes) -> float:
    with Image.open(io.BytesIO(jpeg)) as opened:
        image = opened.convert("RGB")
    with _one_at_a_time:
        score = (
            0.32 * scenery(image)
            + 0.24 * looks(image)
            + 0.24 * basics(image)
            + 0.20 * colour(image)
        )
        face = widest_face(image)
    if face >= _PORTRAIT_FACE:
        score *= 0.3
    elif face >= _SMALL_FACE:
        score *= 0.7
    return round(float(score), 3)
