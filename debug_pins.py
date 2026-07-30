"""
Debug script: shows the RAW JSON that the Apify actor returns when fetching
pins from a single Pinterest board. Run this, then paste the full output
back so the fetch_board_pins() / extract_image_url() logic can be fixed
with the real field names instead of guesses.

Usage:
    python debug_pins.py "https://www.pinterest.com/vautierlionel/oscilloscope/"

(Uses the APIFY_TOKEN environment variable — make sure you've already run
$env:APIFY_TOKEN="..." in this same terminal session before running this.)
"""

import json
import os
import sys

import requests

if len(sys.argv) < 2:
    print("Usage: python debug_pins.py <pinterest_board_url>")
    sys.exit(1)

board_url = sys.argv[1]
token = os.environ.get("APIFY_TOKEN")

if not token:
    print("APIFY_TOKEN not set in this terminal session. Run:")
    print('  $env:APIFY_TOKEN="your_token_here"')
    sys.exit(1)

actor_id = "fatihtahta~pinterest-scraper-search"
url = f"https://api.apify.com/v2/acts/{actor_id}/run-sync-get-dataset-items"
payload = {"startUrls": [board_url], "limit": 3}
params = {"token": token}

print(f"Requesting pins for: {board_url}")
resp = requests.post(url, params=params, json=payload, timeout=90)
resp.raise_for_status()
data = resp.json()

print(f"\nTotal items returned: {len(data)}\n")
print("=" * 70)
print("RAW JSON of first item:")
print("=" * 70)
if data:
    print(json.dumps(data[0], indent=2, ensure_ascii=False))
else:
    print("(empty — no items returned at all for this board)")
