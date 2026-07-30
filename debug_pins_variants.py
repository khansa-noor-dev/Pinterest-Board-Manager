"""
Tries several different payload shapes against the Apify actor to find out
which one actually returns pins for a board URL. Run this once, share the
output, and the correct payload format can be locked in.

Usage:
    python debug_pins_variants.py "https://www.pinterest.com/vautierlionel/oscilloscope/"
"""

import json
import os
import sys

import requests

if len(sys.argv) < 2:
    print("Usage: python debug_pins_variants.py <pinterest_board_url>")
    sys.exit(1)

board_url = sys.argv[1]
token = os.environ.get("APIFY_TOKEN")

if not token:
    print("APIFY_TOKEN not set. Run: $env:APIFY_TOKEN=\"your_token_here\"")
    sys.exit(1)

actor_id = "fatihtahta~pinterest-scraper-search"
url = f"https://api.apify.com/v2/acts/{actor_id}/run-sync-get-dataset-items"
params = {"token": token}

variants = {
    "A: startUrls as plain strings": {"startUrls": [board_url], "limit": 2},
    "B: startUrls as {url: ...} objects": {"startUrls": [{"url": board_url}], "limit": 2},
    "C: startUrls + type=pins": {"startUrls": [board_url], "type": "pins", "limit": 2},
    "D: startUrls + resultsType=pins": {"startUrls": [board_url], "resultsType": "pins", "limit": 2},
    "E: startUrls + maxItems instead of limit": {"startUrls": [board_url], "maxItems": 2},
}

for label, payload in variants.items():
    print("=" * 70)
    print(label)
    print("Payload:", json.dumps(payload))
    try:
        resp = requests.post(url, params=params, json=payload, timeout=90)
        print("HTTP status:", resp.status_code)
        if resp.status_code >= 400:
            print("Error body:", resp.text[:500])
            continue
        data = resp.json()
        print(f"Items returned: {len(data)}")
        if data:
            print("First item keys:", list(data[0].keys()))
            print("First item (truncated):")
            print(json.dumps(data[0], indent=2, ensure_ascii=False)[:1500])
    except Exception as e:
        print("Request failed:", e)
    print()
