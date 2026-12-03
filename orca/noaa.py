"""NOAA Coral Reef Watch Regional Virtual Station text import."""

from __future__ import annotations

import math
from datetime import date
from urllib.request import Request, urlopen

from .workflow import DataError, MAX_ROWS

STATIONS = {"florida_keys": "Florida Keys", "southeast_florida": "Southeast Florida",
            "cheeca_rocks": "Cheeca Rocks"}
BASE = "https://coralreefwatch.noaa.gov/product/vs/data/"
SOURCE = BASE + "florida_keys.txt"
STATION_SOURCES = {
    "florida_keys": SOURCE,
    "southeast_florida": BASE + "southeast_florida.txt",
    "cheeca_rocks": "https://www.coralreefwatch.noaa.gov/product/vs_single_pixel_exp/data/"
                    "AtlanticOcean_Florida_FloridaKeys_CheecaRocks.txt",
}
HEADER = "YYYY MM DD SST_MIN SST_MAX SST@90th_HS SSTA@90th_HS 90th_HS>0 DHW_from_90th_HS>1 BAA_7day_max"
PIXEL_HEADER = "YYYY, MM, DD, SST, SSTA, HS, DHW, BAA, BAA_7Day_Max"


def parse_station_text(content: str, station: str = "florida_keys",
                       start: str | None = None, end: str | None = None) -> list[dict]:
    if station not in STATIONS:
        raise DataError("Unknown NOAA station")
    begin = date.fromisoformat(start) if start else date.min
    finish = date.fromisoformat(end) if end else date.max
    if begin > finish:
        raise DataError("Start date must be on or before end date")
    lines = content.splitlines()
    pixel = station == "cheeca_rocks"
    header_index = 18 if pixel else 21
    header = PIXEL_HEADER if pixel else HEADER
    if len(lines) <= header_index or lines[header_index].strip() != header or lines[1].strip() != STATIONS[station]:
        raise DataError("NOAA station header or columns do not match the documented format")
    rows = []
    seen_days = set()
    for number, line in enumerate(lines[header_index + 1:], start=header_index + 2):
        if not line.strip():
            continue
        parts = line.split(",") if pixel else line.split()
        if len(parts) != (9 if pixel else 10):
            raise DataError(f"Malformed NOAA record at line {number}")
        try:
            day = date(*(int(value) for value in parts[:3]))
            if day < begin or day > finish:
                continue
            if day in seen_days:
                raise ValueError("duplicate station date")
            measurements = [float(value) for value in parts[3:-1]]
            alert = int(parts[-1])
            if pixel:
                sst, anomaly, hotspot, dhw, daily_alert = measurements
                if daily_alert not in range(8):
                    raise ValueError("invalid daily alert code")
                sst_min = sst_max = None
            else:
                sst_min, sst_max, sst, anomaly, hotspot, dhw = measurements
            if not all(math.isfinite(value) for value in measurements) or dhw < 0 or alert not in range(8):
                raise ValueError("invalid measurement or alert code")
            rows.append({"id": f"noaa-{station}-{day.isoformat()}", "site": STATIONS[station],
                         "date": day.isoformat(), "source": STATION_SOURCES[station],
                         "sea_surface_temp_c": sst, "temp_anomaly_c": anomaly,
                         "dhw_c_weeks": dhw, "bleaching_observed": None,
                         "record_type": "satellite_pixel" if pixel else "satellite_region",
                         "sst_min_c": sst_min, "sst_max_c": sst_max,
                         "hotspot_c": hotspot, "baa_7d_max": alert})
            seen_days.add(day)
        except ValueError as exc:
            raise DataError(f"Invalid NOAA record at line {number}: {exc}") from exc
        if len(rows) > MAX_ROWS:
            raise DataError(f"Select a window with at most {MAX_ROWS} records")
    if not rows:
        raise DataError("No NOAA records in the selected dates")
    return rows


def fetch_station(station: str, start: str, end: str) -> list[dict]:
    if station not in STATIONS:
        raise DataError("Unknown NOAA station")
    days = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
    if days < 1:
        raise DataError("Start date must be on or before end date")
    if days > 366:
        raise DataError("Choose a NOAA window of at most 366 days")
    request = Request(STATION_SOURCES[station], headers={"User-Agent": "ORCA-university-research/1.0"})
    try:
        with urlopen(request, timeout=15) as response:
            raw = response.read(5_000_001)
        if len(raw) > 5_000_000:
            raise DataError("NOAA export exceeded the 5 MB download limit")
        return parse_station_text(raw.decode("utf-8-sig"), station, start, end)
    except (OSError, UnicodeDecodeError) as exc:
        raise DataError("NOAA download unavailable; use the bundled offline excerpt") from exc
