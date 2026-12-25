import os
import requests 
from dotenv import load_dotenv

load_dotenv()
key = os.getenv("SARVAM_API_KEY")

url = "https://api.sarvam.ai/v1/chat/completions"
headers = {"api-subscription-key": key, "Content-Type": "application/json"}
body = {
    "model" : "sarvam-105b",
    "messages" : [{"role" : "user", "content": "Hello, Sarvam!"}],
    "reasoning_effort" : None,
    "max_tokens" : 200,
}

response = requests.post(url, headers=headers, json=body, timeout=30)

if response.status_code == 200:
    data = response.json()
    print(data["choices"][0]["message"]["content"])
else:
    print("Request failed:  ", response.status_code, response.text)