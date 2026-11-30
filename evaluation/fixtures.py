"""Archived NOAA windows and separately attributed field observations."""

from pathlib import Path

from orca.api import DATASETS
from orca.noaa import parse_station_text
from orca.workflow import load_csv

DATA = Path(__file__).resolve().parents[1] / "data"
FIELD_SOURCE = "https://www.aoml.noaa.gov/media-resources/"
STATION_FILES = {
    "noaa-eval": ("florida_keys_2023_eval_windows.txt", "florida_keys"),
    "cheeca-rocks": ("cheeca_rocks_windows.txt", "cheeca_rocks"),
    "southeast-florida": ("southeast_florida_windows.txt", "southeast_florida"),
}


def datasets_for(suite):
    data = dict(DATASETS)
    selected = ("noaa-eval",) if suite == "noaa" else (
        ("cheeca-rocks", "southeast-florida") if suite == "reefs" else ())
    for key in selected:
        file, station = STATION_FILES[key]
        data[key] = parse_station_text((DATA / file).read_text(encoding="utf-8"), station)
    if suite == "reefs":
        data["cheeca-rocks"].extend(
            {**row, "id": f"aoml-cheeca_rocks-{row['date']}", "record_type": "field"}
            for row in load_csv(DATA / "cheeca_rocks_field.csv")
        )
    return data
