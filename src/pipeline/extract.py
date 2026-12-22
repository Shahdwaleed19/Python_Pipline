import requests
import json   
from pathlib import Path  
class USGSClient:
    url = 'https://earthquake.usgs.gov/fdsnws/event/1/query'
    
    def __init__(self,timeout=30):
        self.timeout=timeout
        
    def fetch_data(self,start,end):
        params = {
            'format' : 'geojson',
            'starttime' : start,
            'endtime' : end
        }
        response = requests.get(self.url,params=params,timeout=self.timeout)
        response.raise_for_status()
        geo_data = response.json()
        return geo_data

    def bronze_data(self,data,start,end,output_dir):
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True,exist_ok=True)
        
        file_path = output_dir / f'earthquake_{start}_{end}.json'
        
        with open(file_path,'w',encoding='utf-8') as f:
            json.dump(data, f, indent= 4, ensure_ascii=False)
            
        return file_path
        
    