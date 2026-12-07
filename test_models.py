import requests

data = requests.get("https://openrouter.ai/api/v1/models").json()["data"]
for m in data:
    if m["id"].endswith(":free"):
        print(m["id"])