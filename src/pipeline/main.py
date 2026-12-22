from pathlib import Path
from pipeline.extract import USGSClient

if __name__ == "__main__":
    client = USGSClient()

    start = "2026-12-01"
    end = "2026-12-02"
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