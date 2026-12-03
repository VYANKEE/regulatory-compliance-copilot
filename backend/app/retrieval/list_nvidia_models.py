"""One-off helper: fetches the live model list from the NVIDIA API (models
are deprecated often, so hardcoded names are not reliable)."""

import os

import requests
from dotenv import load_dotenv

load_dotenv()
key = os.getenv("NVIDIA_API_KEY")
if not key:
    raise SystemExit("NVIDIA_API_KEY not found in .env.")

resp = requests.get(
    "https://integrate.api.nvidia.com/v1/models",
    headers={"Authorization": f"Bearer {key}"},
    timeout=30,
)
resp.raise_for_status()
data = resp.json()["data"]

print("=== EMBEDDING models ===")
for m in data:
    mid = m["id"]
    if "embed" in mid.lower():
        print(mid)

print("\n=== CHAT/INSTRUCT models (sample, llama/mistral/qwen) ===")
for m in data:
    mid = m["id"].lower()
    if any(k in mid for k in ["llama", "mistral", "qwen", "instruct"]):
        print(m["id"])
