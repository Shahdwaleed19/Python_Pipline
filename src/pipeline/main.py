from datetime import datetime, timezone
from pathlib import Path

from pipeline.extract import USGSClient
from pipeline.logger import setup_logging
from pipeline.transform import SilverTransformer

if __name__ == "__main__":
    setup_logging()

    client = USGSClient()

    start = "2026-12-07"
    end = "2026-12-09"
    output_dir = Path("data") / "bronze"

    data = client.fetch_data(start, end)

    print(f"Fetched {len(data['features'])} features.")

    file_path = client.bronze_data(
        data=data,
        start=start,
        end=end,
        output_dir=output_dir
    )

    print(f"Data saved to: {file_path}")

    transformer = SilverTransformer(
        input_dir=output_dir,
        output_dir=Path("data") / "silver",
        state_file=Path("data") / "Processed_data.json",
        ingested_at=datetime.now(timezone.utc)
    )

    transformer.run()
