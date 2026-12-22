import pytest
import requests
from unittest import mock
from pathlib import Path
import json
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
   

   
@mock.patch('pipeline.extract.requests.get')
def test_fetch_success(mock_func,client):
    # Sample data to be returned by the fake response
    sample_data = {
        "type": "FeatureCollection",
        "metadata": {
            "count": 2,
            "status": 200
        },
        "features": [
            {"id": "abc123", "properties": {"mag": 5.0}},
            {"id": "def456", "properties": {"mag": 4.5}}
        ]
    }

    # Create a fake response object
    fake_response = FakeResponse(sample_data)

    mock_func.return_value = fake_response

    data = client.fetch_data("2026-12-01", "2026-12-02")

    assert data == sample_data

@mock.patch('pipeline.extract.requests.get')
def test_fetch_raises_on_http_error(mock_func, client):
    # Create a fake response object that simulates an HTTP error
    fake_response = FakeResponse({}, status_code=404)

    mock_func.return_value = fake_response

    with pytest.raises(requests.HTTPError):
        client.fetch_data("2026-12-01", "2026-12-02")
  
  
@mock.patch('pipeline.extract.requests.get')
def test_fetch_preserves_metadata(mock_func, client):
    sample_data = {
        "type": "FeatureCollection",
        "metadata": {"count": 2, "status": 200},
        "features": [{"id": "abc123"}, {"id": "def456"}]
    }

    mock_func.return_value = FakeResponse(sample_data)

    data = client.fetch_data("2026-12-01", "2026-12-02")

    assert data["metadata"] == sample_data["metadata"]
    assert data["features"] == sample_data["features"]

@mock.patch('pipeline.extract.requests.get')
def test_fetch_sends_correct_params(mock_func, client):

    mock_func.return_value = FakeResponse({"features": []})
    
    client.fetch_data("2026-12-01", "2026-12-02")

    mock_func.assert_called_once()

    _,kwargs = mock_func.call_args
    assert kwargs['params'] == {
        "format": "geojson",
        "starttime": "2026-12-01",
        "endtime": "2026-12-02"
    }
    
@mock.patch('pipeline.extract.requests.get')
def test_fetch_uses_timeout(mock_func, client):
    
    fake_response = FakeResponse({"features": []})
    mock_func.return_value = fake_response

    client.fetch_data("2026-12-01", "2026-12-02")
    
    mock_func.assert_called_once()
    _,kwargs = mock_func.call_args

    assert kwargs["timeout"] == client.timeout
    
    
def test_bronze_dir(client,tmp_path):
    output_dir = tmp_path / 'data' / 'bronze'

    client.bronze_data([],'2026-12-20','2026-12-21',output_dir)
    
    assert output_dir.is_dir()
    
def test_bronze_correct_path(client,tmp_path):
    output_dir = tmp_path / 'data' / 'bronze'

    file_path = client.bronze_data([],'2026-12-20','2026-12-21',output_dir).resolve()
    
    expected_path = (
        output_dir /
        'earthquake_2026-12-20_2026-12-21.json'
    ).resolve()

    assert file_path == expected_path
    
def test_bronze_data_json(client,tmp_path):
    sample_data = {
        "type": "FeatureCollection",
        "metadata": {
            "count": 2,
            "status": 200
        },
        "features": [
            {"id": "abc123", "properties": {"mag": 5.0}},
            {"id": "def456", "properties": {"mag": 4.5}}
        ]
    }
       
    file_path = client.bronze_data(sample_data,'2026-12-20','2026-12-21',tmp_path)
    
    assert file_path.exists()
    
    with open(file_path,'r',encoding='utf-8')as f:
        saved_data = json.load(f)
        
    assert saved_data == sample_data