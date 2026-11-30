"""Archived NOAA windows and separately attributed field observations."""

from orca.datasets import DATASETS, station_fixture


def datasets_for(suite):
    data = dict(DATASETS)
    if suite == "noaa":
        data["noaa-eval"] = station_fixture("florida_keys_2023_eval_windows.txt", "florida_keys")
    return data
