import os, httpx
from dotenv import load_dotenv

load_dotenv()
url = "https://api.data.gov.in/resource/9ef84268-d588-465a-a308-a864a43d0070"
params = {
    "api-key": os.environ["DATA_GOV_API_KEY"],
    "format": "json",
    "limit": 100,
    "filters[state.keyword]": "Maharashtra",
    # "filters[district]": "Nashik",
}

headers = {
    "accept": "application/json",
    "User-Agent": "PostmanRuntime/7.43.0",
}

r = httpx.get(url, params=params, headers=headers, timeout=50)
r.raise_for_status()
data = r.json()

print("Total available:", data.get("total"))
print("Returned now:", len(data.get("records", [])))
