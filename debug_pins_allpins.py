"""
Confirms the correct payload: type="all-pins" for fetching a board's pins.

Usage:
    python debug_pins_allpins.py "https://www.pinterest.com/vautierlionel/oscilloscope/"
"""

import json
import os
import sys

import requests

if len(sys.argv) < 2:
    print("Usage: python debug_pins_allpins.py <pinterest_board_url>")
    sys.exit(1)

board_url = sys.argv[1]
token = os.environ.get("APIFY_TOKEN")

if not token:
    print("APIFY_TOKEN not set. Run: $env:APIFY_TOKEN=\"your_token_here\"")
    sys.exit(1)

actor_id = "fatihtahta~pinterest-scraper-search"
url = f"https://api.apify.com/v2/acts/{actor_id}/run-sync-get-dataset-items"
params = {"token": token}
payload = {"startUrls": [board_url], "type": "all-pins", "limit": 3}

print("Payload:", json.dumps(payload))
resp = requests.post(url, params=params, json=payload, timeout=90)
print("HTTP status:", resp.status_code)

if resp.status_code >= 400:
    print("Error body:", resp.text[:800])
    sys.exit(1)

data = resp.json()
print(f"\nItems returned: {len(data)}\n")
if data:
    print("First item keys:", list(data[0].keys()))
    print("\nFull first item:")
    print(json.dumps(data[0], indent=2, ensure_ascii=False))
