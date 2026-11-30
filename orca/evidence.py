"""Compact model inputs derived from the complete set of selected records."""

import json

MODEL_EVIDENCE_ROWS = 24
MAX_PROMPT_BYTES = 24_000


def model_context(rows):
    """Keep extrema, observation examples and time coverage alongside full counts."""
    measured = [row for row in rows if row["dhw_c_weeks"] is not None]
    alerts = [row for row in rows if row.get("baa_7d_max") is not None]
    positive = [row for row in rows if row["bleaching_observed"] is True]
    negative = [row for row in rows if row["bleaching_observed"] is False]
    counts = {"records": len(rows), "dhw_measurements": len(measured),
              "bleaching_positive": len(positive), "bleaching_negative": len(negative),
              "bleaching_unrecorded": len(rows) - len(positive) - len(negative),
              "unique_dates": len({row["date"] for row in rows})}
    if len(rows) <= MODEL_EVIDENCE_ROWS:
        selected = rows
    else:
        key_rows = [rows[0], rows[-1]]
        if measured:
            key_rows.append(max(measured, key=lambda row: row["dhw_c_weeks"]))
        if alerts:
            key_rows.append(max(alerts, key=lambda row: row["baa_7d_max"]))
        for observations in (positive, negative):
            if observations:
                key_rows.extend((observations[0], observations[-1]))
        slots = MODEL_EVIDENCE_ROWS - len(key_rows)
        key_rows.extend(rows[i * (len(rows) - 1) // (slots + 1)] for i in range(1, slots + 1))
        selected = sorted({row["id"]: row for row in key_rows}.values(), key=lambda row: row["date"])
    fields = ("id", "date", "sea_surface_temp_c", "temp_anomaly_c", "dhw_c_weeks",
              "bleaching_observed", "baa_7d_max", "hotspot_c")
    sample = [{field: row[field] for field in fields if row.get(field) is not None} for row in selected]
    counts["sampled_records"] = len(sample)
    return {"evidence": sample, "coverage": counts}


def prompt_bytes(prompt):
    return len(json.dumps(prompt).encode("utf-8"))
