from pipeline.extract import USGSClient

if __name__ == "__main__":
    client = USGSClient()
    features = client.fetch("2026-12-01", "2026-12-02")
    print(f"Fetched {len(features)} features.")