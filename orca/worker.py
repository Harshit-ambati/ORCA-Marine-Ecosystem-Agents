"""Process queued investigations independently of browser connections."""

import argparse
import logging
import time

from .datasets import DATASETS
from .storage import store
from .workflow import DataError, investigate

log = logging.getLogger(__name__)


def process_one(storage):
    job = storage.claim()
    if job is None:
        return False
    identifier, request = job
    dataset_id = request.pop("dataset_id")
    try:
        rows = DATASETS.get(dataset_id)
        if rows is None:
            rows = storage.dataset(dataset_id)
        if rows is None:
            raise DataError("The dataset for this investigation could not be found.")
        report = investigate(rows, **request)
    except DataError as exc:
        storage.finish(identifier, error=str(exc))
    except Exception:
        log.exception("Investigation %s failed", identifier)
        storage.finish(identifier, error="Investigation failed. Check the worker logs.")
    else:
        storage.finish(identifier, report=report)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="Process at most one queued investigation")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    log.info("ORCA worker ready")
    if args.once:
        process_one(store)
        return
    try:
        while True:
            try:
                if process_one(store):
                    continue
            except Exception as exc:
                log.warning("Worker storage unavailable (%s)", type(exc).__name__)
            time.sleep(2)
    except KeyboardInterrupt:
        return


if __name__ == "__main__":
    main()
