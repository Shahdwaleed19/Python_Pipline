"""Backfill: load a long period from the USGS API into bronze, then silver.

Why chunks
    The USGS API returns at most 20,000 events per request. A bigger window
    is refused with HTTP 400 ("... matching events exceeds search limit of
    20000"). Two months of global data is ~23,000 events, so the period is
    cut into fixed windows (default 7 days, ~2,700 events), and a window
    that is still too big (an aftershock swarm) is split in half until it fits.

Why the windows touch
    The API's end time is exclusive. Each window starts exactly where the
    previous one ended, so no day falls between two windows (that is how the
    2026-12-06 gap happened when windows were typed by hand).

Re-running
    A window whose bronze file already exists is skipped, so a backfill that
    stopped half-way can simply be started again. Use --overwrite to fetch
    everything again.

Run from the repo root:
    PYTHONPATH=src python -m pipeline.backfill --start 2026-01-01 --end 2026-12-31
"""

import argparse
import logging
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

from pipeline.extract import USGSClient
from pipeline.logger import setup_logging
from pipeline.transform import SilverTransformer

logger = logging.getLogger(__name__)

SEARCH_LIMIT_MESSAGE = "exceeds search limit"
RETRYABLE_STATUS = {429, 500, 502, 503, 504}


def date_windows(start: date, end: date, days: int) -> list[tuple[date, date]]:
    """Cut [start, end) into touching windows of `days` days; the last may be shorter."""
    if days < 1:
        raise ValueError(f"days must be at least 1, got {days}")
    if start >= end:
        raise ValueError(f"start ({start}) must be before end ({end})")

    windows = []
    current = start
    while current < end:
        window_end = min(current + timedelta(days=days), end)
        windows.append((current, window_end))
        current = window_end
    return windows


def is_search_limit_error(error: requests.HTTPError) -> bool:
    """True when USGS refused the request because the window has too many events."""
    response = error.response
    return (
        response is not None
        and response.status_code == 400
        and SEARCH_LIMIT_MESSAGE in response.text
    )


def is_retryable(error: requests.RequestException) -> bool:
    """Timeouts, dropped connections, rate limits and server errors are worth retrying."""
    if isinstance(error, (requests.Timeout, requests.ConnectionError)):
        return True
    response = getattr(error, "response", None)
    return response is not None and response.status_code in RETRYABLE_STATUS


class Backfiller:
    def __init__(
        self,
        client: USGSClient,
        output_dir: Path,
        chunk_days: int = 7,
        pause_seconds: float = 1.0,
        max_attempts: int = 3,
        overwrite: bool = False,
    ):
        self.client = client
        self.output_dir = Path(output_dir)
        self.chunk_days = chunk_days
        self.pause_seconds = pause_seconds
        self.max_attempts = max_attempts
        self.overwrite = overwrite

    def bronze_path(self, start: date, end: date) -> Path:
        # Same name USGSClient.bronze_data writes.
        return self.output_dir / f"earthquake_{start.isoformat()}_{end.isoformat()}.json"

    def fetch_with_retry(self, start: date, end: date) -> dict:
        for attempt in range(1, self.max_attempts + 1):
            try:
                return self.client.fetch_data(start.isoformat(), end.isoformat())
            except requests.RequestException as error:
                if not is_retryable(error) or attempt == self.max_attempts:
                    raise
                wait = self.pause_seconds * 2 ** attempt
                logger.warning(
                    "Attempt %d for %s -> %s failed (%s); retrying in %.1fs",
                    attempt, start, end, error, wait,
                )
                time.sleep(wait)
        raise AssertionError("unreachable")

    def fetch_window(self, start: date, end: date) -> list[Path]:
        """Fetch one window into bronze; split it in half if USGS says it is too big."""
        path = self.bronze_path(start, end)
        if path.exists() and not self.overwrite:
            logger.info("Skip %s -> %s: %s already exists", start, end, path.name)
            return []

        try:
            data = self.fetch_with_retry(start, end)
        except requests.HTTPError as error:
            if not is_search_limit_error(error):
                raise
            days = (end - start).days
            if days < 2:
                raise RuntimeError(
                    f"{start} -> {end} has more than 20,000 events even as one day; "
                    "split by hour or by magnitude instead"
                ) from error
            middle = start + timedelta(days=days // 2)
            logger.info("%s -> %s is over the limit; splitting at %s", start, end, middle)
            return self.fetch_window(start, middle) + self.fetch_window(middle, end)

        written = self.client.bronze_data(
            data=data, start=start.isoformat(), end=end.isoformat(), output_dir=self.output_dir
        )
        logger.info("Fetched %s -> %s: %d events", start, end, len(data["features"]))
        time.sleep(self.pause_seconds)  # be polite to the public API
        return [written]

    def run(self, start: date, end: date) -> list[Path]:
        windows = date_windows(start, end, self.chunk_days)
        logger.info("Backfill %s -> %s in %d windows of %d days", start, end, len(windows), self.chunk_days)

        written = []
        for window_start, window_end in windows:
            written += self.fetch_window(window_start, window_end)

        logger.info("Backfill done: %d new bronze files", len(written))
        return written


def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Backfill USGS earthquakes into bronze and silver.")
    parser.add_argument("--start", required=True, type=date.fromisoformat, help="first day, YYYY-MM-DD")
    parser.add_argument("--end", required=True, type=date.fromisoformat, help="end day (exclusive), YYYY-MM-DD")
    parser.add_argument("--chunk-days", type=int, default=7)
    parser.add_argument("--overwrite", action="store_true", help="fetch windows that already exist again")
    return parser.parse_args(argv)


def main(argv=None) -> None:
    setup_logging()
    args = parse_args(argv)

    bronze_dir = Path("data") / "bronze"
    Backfiller(
        client=USGSClient(),
        output_dir=bronze_dir,
        chunk_days=args.chunk_days,
        overwrite=args.overwrite,
    ).run(args.start, args.end)

    SilverTransformer(
        input_dir=bronze_dir,
        output_dir=Path("data") / "silver",
        state_file=Path("data") / "Processed_data.json",
        ingested_at=datetime.now(timezone.utc),
    ).run()


if __name__ == "__main__":
    main()
