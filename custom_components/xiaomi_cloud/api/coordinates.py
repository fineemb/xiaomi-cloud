"""Coordinate validation and conversion."""

import math

PI = math.pi
EARTH_SEMIMAJOR_AXIS = 6378245.0
EARTH_ECCENTRICITY_SQUARED = 0.00669342162296594323


def _outside_china(longitude: float, latitude: float) -> bool:
    return not (72.004 <= longitude <= 137.8347 and 0.8293 <= latitude <= 55.8271)


def _transform_latitude(x: float, y: float) -> float:
    result = -100 + 2 * x + 3 * y + 0.2 * y**2 + 0.1 * x * y
    result += 0.2 * math.sqrt(abs(x))
    result += (20 * math.sin(6 * x * PI) + 20 * math.sin(2 * x * PI)) * 2 / 3
    result += (20 * math.sin(y * PI) + 40 * math.sin(y / 3 * PI)) * 2 / 3
    result += (160 * math.sin(y / 12 * PI) + 320 * math.sin(y * PI / 30)) * 2 / 3
    return result


def _transform_longitude(x: float, y: float) -> float:
    result = 300 + x + 2 * y + 0.1 * x**2 + 0.1 * x * y
    result += 0.1 * math.sqrt(abs(x))
    result += (20 * math.sin(6 * x * PI) + 20 * math.sin(2 * x * PI)) * 2 / 3
    result += (20 * math.sin(x * PI) + 40 * math.sin(x / 3 * PI)) * 2 / 3
    result += (150 * math.sin(x / 12 * PI) + 300 * math.sin(x / 30 * PI)) * 2 / 3
    return result


def gcj02_to_wgs84(longitude: float, latitude: float) -> tuple[float, float]:
    """Convert GCJ-02 coordinates to WGS-84."""
    if _outside_china(longitude, latitude):
        return longitude, latitude

    delta_latitude = _transform_latitude(longitude - 105, latitude - 35)
    delta_longitude = _transform_longitude(longitude - 105, latitude - 35)
    latitude_radians = latitude / 180 * PI
    magic = math.sin(latitude_radians)
    magic = 1 - EARTH_ECCENTRICITY_SQUARED * magic**2
    square_root_magic = math.sqrt(magic)
    delta_latitude = (
        delta_latitude
        * 180
        / (
            (EARTH_SEMIMAJOR_AXIS * (1 - EARTH_ECCENTRICITY_SQUARED))
            / (magic * square_root_magic)
            * PI
        )
    )
    delta_longitude = (
        delta_longitude
        * 180
        / (EARTH_SEMIMAJOR_AXIS / square_root_magic * math.cos(latitude_radians) * PI)
    )
    return longitude - delta_longitude, latitude - delta_latitude


def select_location(locations, coordinate_type):
    """Select valid declared coordinates, including zero; convert only GCJ02."""
    candidates = []
    for location in locations:
        if not isinstance(location, dict):
            continue
        lat, lon = location.get("latitude"), location.get("longitude")
        if (
            isinstance(lat, bool)
            or isinstance(lon, bool)
            or not isinstance(lat, (int, float))
            or not isinstance(lon, (int, float))
            or not math.isfinite(lat)
            or not math.isfinite(lon)
            or not -90 <= lat <= 90
            or not -180 <= lon <= 180
        ):
            continue
        candidates.append(location)
    preferred = (
        ("original", "wgs84", "google", "gcj02", "autonavi")
        if coordinate_type == "original"
        else (coordinate_type,)
    )
    selected = next(
        (
            loc
            for kind in preferred
            for loc in candidates
            if loc.get("coordinateType") == kind
        ),
        None,
    )
    if selected is None:
        return None
    selected = dict(selected)
    if coordinate_type == "original":
        if selected["coordinateType"] in ("google", "gcj02", "autonavi"):
            selected["longitude"], selected["latitude"] = gcj02_to_wgs84(
                selected["longitude"], selected["latitude"]
            )
        selected["coordinateType"] = "wgs84"
    return selected
