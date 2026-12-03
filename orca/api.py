"""ORCA HTTP API and static user interface."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi import Response
from fastapi.staticfiles import StaticFiles
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from .datasets import DATASETS, OFFLINE, SAMPLE
from .knowledge import answer_question
from .noaa import STATIONS, fetch_station
from .storage import store
from .workflow import DataError, investigate, parse_csv, validate_investigation

ROOT = Path(__file__).resolve().parent.parent
MAX_BYTES = 2_000_000
app = FastAPI(title="ORCA Marine Ecosystem Investigation", version="0.1.0")
app.mount("/static", StaticFiles(directory=ROOT / "web"), name="static")


class Investigation(BaseModel):
    dataset_id: str = "sample"
    site: str = Field(min_length=1, max_length=120)
    start: str
    end: str
    question: str = Field(min_length=1, max_length=500)
    use_llm: bool = False


class ReferenceQuestion(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    use_llm: bool = False


class NOAAImport(BaseModel):
    station: str = "florida_keys"
    start: str
    end: str


@app.get("/")
def home():
    return FileResponse(ROOT / "web" / "index.html")


@app.get("/api/datasets/{dataset_id}")
def dataset(dataset_id: str):
    rows = get_rows(dataset_id)
    return dataset_info(dataset_id, rows)


def get_rows(dataset_id):
    rows = DATASETS.get(dataset_id)
    if rows is None:
        rows = store.dataset(dataset_id)
    if rows is None:
        raise HTTPException(404, "Dataset not found")
    return rows


def dataset_info(dataset_id, rows):
    return {"id": dataset_id, "sites": sorted({r["site"] for r in rows}),
            "start": min(r["date"] for r in rows), "end": max(r["date"] for r in rows),
            "rows": len(rows), "synthetic": all(r["source"].lower().startswith("synthetic") for r in rows),
            "source": rows[0]["source"]}


@app.post("/api/knowledge/ask")
def ask_reference_question(request: ReferenceQuestion):
    try:
        return answer_question(request.question, request.use_llm)
    except DataError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/noaa/stations")
def noaa_stations():
    return STATIONS


@app.post("/api/noaa/import")
def noaa_import(request: NOAAImport):
    try:
        rows = fetch_station(request.station, request.start, request.end)
    except (DataError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return dataset_info(store.save_dataset(rows), rows)


@app.post("/api/datasets")
async def upload(file: UploadFile = File(...)):
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(400, "Upload a .csv file")
    content = await file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise HTTPException(413, "CSV must be at most 2 MB")
    try:
        rows = parse_csv(content)
    except DataError as exc:
        raise HTTPException(400, str(exc)) from exc
    identifier = await run_in_threadpool(store.save_dataset, rows)
    return dataset_info(identifier, rows)


@app.post("/api/investigate")
def run(request: Investigation):
    rows = get_rows(request.dataset_id)
    try:
        report = investigate(rows, request.site, request.start, request.end,
                             request.question, request.use_llm)
        return store.save_report(report)
    except (DataError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/investigate/stream")
def run_stream(request: Investigation):
    """Stream completed graph steps as newline-delimited JSON, then the reviewed report."""
    rows = get_rows(request.dataset_id)
    try:
        validate_investigation(request.site, request.start, request.end, request.question, request.use_llm)
    except (DataError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc

    def events():
        from .graph import graph_events
        try:
            for event in graph_events(rows, request.site, request.start, request.end,
                                      request.question, request.use_llm):
                if event["type"] == "result":
                    event = {"type": "result", "report": store.save_report(event["report"])}
                yield json.dumps(event, ensure_ascii=False) + "\n"
        except (DataError, ValueError) as exc:
            yield json.dumps({"type": "error", "message": str(exc)}) + "\n"
        except Exception:
            yield json.dumps({"type": "error", "message": "Investigation failed. Check the server logs."}) + "\n"

    return StreamingResponse(events(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/runs", status_code=202)
def enqueue_run(request: Investigation):
    get_rows(request.dataset_id)
    try:
        validate_investigation(request.site, request.start, request.end,
                               request.question, request.use_llm)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"id": store.enqueue(request.model_dump()), "status": "queued"}


@app.get("/api/runs/{identifier}")
def get_run(identifier: str, response: Response):
    run = store.run(identifier)
    if run is None:
        raise HTTPException(404, "Investigation not found")
    response.headers["Cache-Control"] = "no-store"
    return run
