"""
Starts a real (async) Apify actor run for one board URL, waits for it to
finish, then prints the run status AND the tail of the run log — so we can
see the actual reason if it's returning 0 pins (blocked, timeout, empty
board, proxy issue, etc.) instead of just guessing from item counts.

Usage:
    python debug_run_log.py "https://www.pinterest.com/humberto2961/oscilloscope/"
"""

import json
import os
import sys
import time

import requests

if len(sys.argv) < 2:
    print("Usage: python debug_run_log.py <pinterest_board_url>")
    sys.exit(1)

board_url = sys.argv[1]
token = os.environ.get("APIFY_TOKEN")

if not token:
    print("APIFY_TOKEN not set. Run: $env:APIFY_TOKEN=\"your_token_here\"")
    sys.exit(1)

actor_id = "fatihtahta~pinterest-scraper-search"
start_url = f"https://api.apify.com/v2/acts/{actor_id}/runs"
params = {"token": token}
payload = {"startUrls": [board_url], "type": "all-pins", "limit": 3}

print("Starting actor run...")
resp = requests.post(start_url, params=params, json=payload, timeout=60)
resp.raise_for_status()
run_info = resp.json()["data"]
run_id = run_info["id"]
print(f"Run ID: {run_id}")
print(f"Initial status: {run_info['status']}")

status_url = f"https://api.apify.com/v2/actor-runs/{run_id}"

# Poll every 5 seconds, up to 2 minutes
for i in range(24):
    time.sleep(5)
    r = requests.get(status_url, params=params, timeout=30)
    r.raise_for_status()
    data = r.json()["data"]
    status = data["status"]
    print(f"[{i * 5}s] status: {status}")
    if status in ("SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"):
        break

print("\n" + "=" * 70)
print("FINAL RUN INFO")
print("=" * 70)
print(json.dumps({
    "status": data["status"],
    "statusMessage": data.get("statusMessage"),
    "defaultDatasetId": data.get("defaultDatasetId"),
    "exitCode": data.get("exitCode"),
}, indent=2))

# Fetch dataset items
dataset_id = data.get("defaultDatasetId")
if dataset_id:
    items_url = f"https://api.apify.com/v2/datasets/{dataset_id}/items"
    ir = requests.get(items_url, params=params, timeout=30)
    items = ir.json()
    print(f"\nDataset items count: {len(items)}")
    if items:
        print("First item:", json.dumps(items[0], indent=2, ensure_ascii=False)[:1000])

# Fetch log tail
print("\n" + "=" * 70)
print("LOG TAIL (last part of run log)")
print("=" * 70)
log_url = f"https://api.apify.com/v2/logs/{run_id}"
lr = requests.get(log_url, params=params, timeout=30)
log_text = lr.text
print(log_text[-3000:])  # last ~3000 characters
