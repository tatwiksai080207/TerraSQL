from __future__ import annotations

import re
from typing import Any, Dict, List

import requests

from src.config import settings

_COORD_RE = re.compile(
    r"^\s*([-+]?\d{1,2}(?:\.\d+)?)\s*[,;\s]\s*([-+]?\d{1,3}(?:\.\d+)?)\s*$"
)


def geocode_query(query: str, limit: int = 6) -> List[Dict[str, Any]]:
    """Resolve coordinates locally or query configured Nominatim geocoding provider."""
    q = (query or "").strip()
    if not q:
        return []

    # 1. Direct lat, lon coordinate match (zero external network dependency)
    m = _COORD_RE.match(q)
    if m:
        lat = float(m.group(1))
        lon = float(m.group(2))
        if -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
            delta = 0.008
            return [
                {
                    "display_name": f"Coordinates ({lat:.5f}°, {lon:.5f}°)",
                    "lat": lat,
                    "lon": lon,
                    "bbox": [
                        max(-180.0, lon - delta),
                        max(-90.0, lat - delta),
                        min(180.0, lon + delta),
                        min(90.0, lat + delta),
                    ],
                    "place_type": "coordinates",
                    "provider": "local_coordinate_parser",
                }
            ]

    # 2. Configurable Nominatim OSM Geocoder
    base_url = settings.GEOCODER_URL.rstrip("/")
    if not base_url:
        return []

    resp = requests.get(
        f"{base_url}/search",
        params={
            "q": q,
            "format": "jsonv2",
            "limit": max(1, min(limit, 10)),
            "addressdetails": 1,
        },
        headers={"User-Agent": settings.GEOCODER_USER_AGENT},
        timeout=10,
    )
    resp.raise_for_status()
    raw_items = resp.json()

    results: List[Dict[str, Any]] = []
    for item in raw_items:
        bb = item.get("boundingbox")
        # Nominatim returns [south, north, west, east]
        if isinstance(bb, list) and len(bb) == 4:
            south, north, west, east = [float(x) for x in bb]
            bbox = [west, south, east, north]
        else:
            lat = float(item["lat"])
            lon = float(item["lon"])
            bbox = [lon - 0.01, lat - 0.01, lon + 0.01, lat + 0.01]

        results.append(
            {
                "display_name": str(item.get("display_name", q)),
                "lat": float(item["lat"]),
                "lon": float(item["lon"]),
                "bbox": bbox,
                "place_type": str(item.get("type") or item.get("class") or "place"),
                "provider": "nominatim_osm",
            }
        )
    return results
