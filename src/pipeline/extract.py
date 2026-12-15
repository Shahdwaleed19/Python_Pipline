import requests


class USGSClient:
    """Talks to the USGS earthquake API. Fetches raw data only, no cleaning."""

    BASE_URL = "https://earthquake.usgs.gov/fdsnws/event/1/query"

    def __init__(self, timeout=30):
        self.timeout = timeout

    def fetch(self, start, end):
        """Return the list of raw features between start and end."""
        response = requests.get(
            self.BASE_URL,
            params={
                "format": "geojson",
                "starttime": start,
                "endtime": end
            },
            timeout=self.timeout
        )
        response.raise_for_status()
        data = response.json()
        features = data["features"]
        return features

            