import pandas as pd
import json

with open("data\\bronze\\earthquake_2026-12-01_2026-12-02.json",'r') as f:
    data = json.load(f)
df = pd.json_normalize(data['features'])
print(df.head(3))