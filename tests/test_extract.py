import pytest
import requests
from pipeline.extract import USGSClient


@pytest.fixture
def client():
    return USGSClient()


class FakeResponse:
    def __init__(self, data, status_code=200):
        self._data = data
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"Error occurred while fetching data. Status code: {self.status_code}")

    def json(self):
        return self._data
   

   

def test_fetch_success(monkeypatch, client):
    # Sample data to be returned by the fake response
    sample_data = {
        "features": [
            {"id": "1", "properties": {"mag": 5.0}},
            {"id": "2", "properties": {"mag": 4.5}}
        ]
    }

    # Create a fake response object
    fake_response = FakeResponse(sample_data)

    # Monkeypatch requests.get to return the fake response
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: fake_response)

    features = client.fetch("2026-12-01", "2026-12-02")

    assert features == sample_data["features"]

   
def test_fetch_raises_on_http_error(monkeypatch, client):
    # Create a fake response object that simulates an HTTP error
    fake_response = FakeResponse({}, status_code=404)

    # Monkeypatch requests.get to return the fake response
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: fake_response)

    with pytest.raises(requests.HTTPError):
        client.fetch("2026-12-01", "2026-12-02")
  

def test_fetch_raises_on_missing_features(monkeypatch, client):
    # Sample data without 'features' key
    sample_data = {}

    # Create a fake response object
    fake_response = FakeResponse(sample_data)

    # Monkeypatch requests.get to return the fake response
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: fake_response)

    with pytest.raises(KeyError):
        client.fetch("2026-12-01", "2026-12-02")


def test_fetch_sends_correct_params(monkeypatch, client):
    captured_params = {}

    def fake_get(url, params=None, timeout=None):
        captured_params.update(params)
        return FakeResponse({"features": []})

    monkeypatch.setattr(requests, "get", fake_get)

    client.fetch("2026-12-01", "2026-12-02")

    assert captured_params == {
        "format": "geojson",
        "starttime": "2026-12-01",
        "endtime": "2026-12-02"
    }
    

def test_fetch_uses_timeout(monkeypatch, client):
    captured_timeout = {}

    def fake_get(url, params=None, timeout=None):
        captured_timeout["timeout"] = timeout
        return FakeResponse({"features": []})

    monkeypatch.setattr(requests, "get", fake_get)

    client.fetch("2026-12-01", "2026-12-02")

    assert captured_timeout["timeout"] == client.timeout
