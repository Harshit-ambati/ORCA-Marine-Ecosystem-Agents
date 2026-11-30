"""Source-backed datasets bundled for reproducible investigations."""

from pathlib import Path

from .noaa import parse_station_text
from .workflow import load_csv

DATA = Path(__file__).resolve().parent.parent / "data"
CHEECA_FIELD_SOURCE = "https://www.aoml.noaa.gov/media-resources/"


def station_fixture(filename, station):
    return parse_station_text((DATA / filename).read_text(encoding="utf-8"), station)


SAMPLE = load_csv(DATA / "sample.csv")
OFFLINE = station_fixture("florida_keys_2023_excerpt.txt", "florida_keys")
CHEECA = station_fixture("cheeca_rocks_windows.txt", "cheeca_rocks")
CHEECA += [{**row, "id": f"aoml-cheeca_rocks-{row['date']}", "record_type": "field"}
           for row in load_csv(DATA / "cheeca_rocks_field.csv")]
SOUTHEAST = station_fixture("southeast_florida_windows.txt", "southeast_florida")
DATASETS = {"sample": SAMPLE, "noaa-offline": OFFLINE,
            "cheeca-rocks": CHEECA, "southeast-florida": SOUTHEAST}
