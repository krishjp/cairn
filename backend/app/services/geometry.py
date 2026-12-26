import logging
from shapely.geometry import LineString
import pyproj

logger = logging.getLogger(__name__)

# Transformers for projecting to/from Web Mercator (Metric-ish)
# Web Mercator (3857) is fast and global, suitable for small trims.
project_to_metric = pyproj.Transformer.from_crs(
    "EPSG:4326", "EPSG:3857", always_xy=True
).transform
project_to_wgs84 = pyproj.Transformer.from_crs(
    "EPSG:3857", "EPSG:4326", always_xy=True
).transform


def simplify_geometry(line: LineString, tolerance_deg: float = 0.00001) -> LineString:
    """
    Simplifies geometry using Douglas-Peucker algorithm.
    Tolerance 0.00001 is roughly 1 meter at the equator.
    """
    return line.simplify(tolerance_deg, preserve_topology=True)
