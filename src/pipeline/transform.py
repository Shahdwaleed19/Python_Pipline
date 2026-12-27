"""Bronze -> Silver transformation for USGS earthquake data.

Silver contract: one row per earthquake event, latest known version.

    column          type            nullable  source
    earthquake_id   string          no        id
    event_time      datetime UTC    no        properties.time (epoch ms)
    updated_at      datetime UTC    no        properties.updated (epoch ms)
    magnitude       float           no        properties.mag
    longitude       float           no        geometry.coordinates[0]
    latitude        float           no        geometry.coordinates[1]
    depth_km        float           yes       geometry.coordinates[2]
    significance    Int64           yes       properties.sig
    tsunami         bool            no        properties.tsunami (0/1)
    status          string          no        properties.status
    place           string          yes       properties.place
    mag_type        string          yes       properties.magType
    ingested_at     datetime UTC    no        time the pipeline run started
    source_file     string          no        name of the bronze file

Input-only column: event_type (properties.type), used to keep earthquakes
only, then dropped.

Deduplication happens within one bronze file. The same event can also appear
in more than one bronze file (overlapping windows, re-fetched months); those
duplicates are removed in the gold step that combines all silver files.
"""

import json
import logging
from pathlib import Path
from typing import ClassVar

import pandas as pd

from pipeline.state import FileState

logger = logging.getLogger(__name__)


class SilverTransformer:
    """Turns bronze JSON files into silver Parquet files."""

    # Bronze field -> silver column name. The single place where columns are chosen.
    SOURCE_COLUMNS: ClassVar[dict[str, str]] = {
        'id': 'earthquake_id',
        'properties.mag': 'magnitude',
        'properties.place': 'place',
        'properties.time': 'event_time',
        'properties.updated': 'updated_at',
        'properties.magType': 'mag_type',
        'properties.tsunami': 'tsunami',
        'properties.status': 'status',
        'properties.sig': 'significance',
        'properties.type': 'event_type',
        'geometry.coordinates': 'coordinates',
    }

    COORDINATE_COLUMNS: ClassVar[list[str]] = ['longitude', 'latitude', 'depth_km']

    FLOAT_COLUMNS: ClassVar[list[str]] = ['magnitude', 'longitude', 'latitude', 'depth_km']

    REQUIRED_COLUMNS: ClassVar[list[str]] = [
        'earthquake_id',
        'magnitude',
        'event_time',
        'updated_at',
        'tsunami',
        'status',
        'longitude',
        'latitude',
    ]

    SILVER_COLUMNS: ClassVar[list[str]] = [
        'earthquake_id',
        'event_time',
        'updated_at',
        'magnitude',
        'longitude',
        'latitude',
        'depth_km',
        'significance',
        'tsunami',
        'status',
        'place',
        'mag_type',
        'ingested_at',
        'source_file',
    ]

    def __init__(self, input_dir, output_dir, state_file, ingested_at):
        self.input_dir = Path(input_dir)
        self.output_dir = Path(output_dir)
        self.state = FileState(state_file)
        self.ingested_at = pd.Timestamp(ingested_at)

    def find_new_files(self):
        return [
            f for f in sorted(self.input_dir.glob("*.json"))
            if self.state.needs_processing(f)
        ]

    def transform_file(self, file_path):
        with open(file_path, 'r', encoding='UTF-8') as f:
            data = json.load(f)

        features = data['features']

        if features:
            df = pd.json_normalize(features)
            df = df[list(self.SOURCE_COLUMNS)]
        else:
            # A quiet window with no events is valid. json_normalize([]) has no
            # columns at all, so build an empty frame with the expected ones.
            df = pd.DataFrame(columns=list(self.SOURCE_COLUMNS))

        df = df.rename(columns=self.SOURCE_COLUMNS)

        coordinates = pd.DataFrame(
            df['coordinates'].to_list(),
            index=df.index,
            columns=self.COORDINATE_COLUMNS,
        )
        df[self.COORDINATE_COLUMNS] = coordinates
        df = df.drop(columns='coordinates')

        return df

    def convert_types(self, df):
        df = df.copy()

        df['event_time'] = pd.to_datetime(df['event_time'], unit='ms', utc=True)
        df['updated_at'] = pd.to_datetime(df['updated_at'], unit='ms', utc=True)
        df['significance'] = df["significance"].astype("Int64")
        df[self.FLOAT_COLUMNS] = df[self.FLOAT_COLUMNS].astype(float)

        if df["tsunami"].isna().any():
            raise ValueError("tsunami column contains missing values")

        bad_values = df.loc[~df["tsunami"].isin([0, 1]), "tsunami"].unique()
        if len(bad_values) > 0:
            raise ValueError(
                f"tsunami column contains values other than 0 and 1: {list(bad_values)}"
            )

        df["tsunami"] = df["tsunami"].astype(bool)

        return df

    def deduplicate(self, df):
        df = (
            df.sort_values(by='updated_at', ascending=False)
              .drop_duplicates(subset='earthquake_id', keep='first')
        )

        return df

    def filter_earthquakes(self, df):
        # Runs after deduplicate, so the latest version of each event decides
        # whether it is an earthquake.
        df = df.loc[df['event_type'] == 'earthquake', :]
        df = df.drop(columns='event_type')

        return df

    def drop_missing_info(self, df):
        df = df.dropna(subset=self.REQUIRED_COLUMNS)

        return df

    def tidy_up(self, df, source_file):
        df = df.copy()

        df['ingested_at'] = self.ingested_at
        df['source_file'] = Path(source_file).name
        df = df.reset_index(drop=True)
        df = df[self.SILVER_COLUMNS]

        return df

    def write_silver(self, df, bronze_path):
        self.output_dir.mkdir(parents=True, exist_ok=True)

        bronze_path = Path(bronze_path)
        output_filename = bronze_path.with_suffix(".parquet").name
        output_path = self.output_dir / output_filename

        df.to_parquet(output_path, index=False)

        return output_path

    def transform_bronze_file(self, file_path):
        """Transform one bronze file and return a summary of what happened."""
        df = self.transform_file(file_path)
        rows_read = len(df)

        df = self.convert_types(df)

        df = self.deduplicate(df)
        rows_after_dedup = len(df)

        df = self.filter_earthquakes(df)
        rows_after_filter = len(df)

        df = self.drop_missing_info(df)
        rows_after_drop = len(df)

        df = self.tidy_up(df, file_path)
        output_path = self.write_silver(df, file_path)

        summary = {
            'source_file': Path(file_path).name,
            'output_path': output_path,
            'rows_read': rows_read,
            'duplicates_removed': rows_read - rows_after_dedup,
            'non_earthquakes_removed': rows_after_dedup - rows_after_filter,
            'missing_required_removed': rows_after_filter - rows_after_drop,
            'rows_written': len(df),
        }

        logger.info(
            "%s: read %d, duplicates %d, non-earthquakes %d, missing required %d, wrote %d -> %s",
            summary['source_file'],
            summary['rows_read'],
            summary['duplicates_removed'],
            summary['non_earthquakes_removed'],
            summary['missing_required_removed'],
            summary['rows_written'],
            output_path,
        )

        return summary

    def run(self):
        """Transform every bronze file that is new or changed since the last run."""
        self.state.load()
        new_files = self.find_new_files()

        if not new_files:
            logger.info("No new bronze files to process.")
            return []

        summaries = []
        for file_path in new_files:
            summary = self.transform_bronze_file(file_path)
            summaries.append(summary)

            # Only after the silver file was written.
            self.state.mark_processed(file_path)

        return summaries
