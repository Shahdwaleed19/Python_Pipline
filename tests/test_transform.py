import pytest
from pipeline.transform import flatten_features

def test_flatten_features():
    features = [
        {
            "id": "us7000dflf",
            "properties": {
                "time": 1622547800000,
                "mag": 5.2,
                "place": "100km S of Townsville, Australia"
            },
            "geometry": {
                "coordinates": [146.8, -19.3, 10.0]
            }
        },
        {
            "id": "us7000dfle",
            "properties": {
                "time": 1622547900000,
                "mag": 4.8,
                "place": "50km N of Cairns, Australia"
            },
            "geometry": {
                "coordinates": [145.8, -16.9, 15.0]
            }
        }
    ]

    df = flatten_features(features)

    assert len(df) == 2
    assert df.iloc[0]["id"] == "us7000dflf"
    assert df.iloc[0]["magnitude"] == 5.2
    assert df.iloc[1]["place"] == "50km N of Cairns, Australia"
    assert df.iloc[1]["latitude"] == -16.9