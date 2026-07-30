"""CLI entrypoint for the Pinterest board manager."""

# This script loads extracted keywords, searches Pinterest boards through Apify,
# shortlists relevant boards, and can optionally download a capped set of images.

from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import sys
import time
from pathlib import Path

import requests
from requests import RequestException


def parse_args() -> argparse.Namespace:
    """Parse command-line arguments for the CLI."""
    parser = argparse.ArgumentParser(
        description="Prepare Pinterest board manager inputs and output folders."
    )
    parser.add_argument(
        "--keywords",
        required=True,
        help="Path to a .txt file or .json file containing keywords.",
    )
    parser.add_argument(
        "--token",
        help="Optional Apify API token.",
    )
    parser.add_argument(
        "--boards-per-keyword",
        type=int,
        default=5,
        help="Number of boards to target per keyword.",
    )
    parser.add_argument(
        "--min-score",
        type=float,
        default=0.15,
        help="Minimum relevance score threshold.",
    )
    parser.add_argument(
        "--max-images",
        type=int,
        default=100,
        help="Maximum number of images to process.",
    )
    parser.add_argument(
        "--images-per-board",
        type=int,
        default=None,
        help="Optional number of images per board.",
    )
    parser.add_argument(
        "--output-dir",
        default="./pinterest_output",
        help="Directory for generated output.",
    )
    parser.add_argument(
        "--skip-download",
        action="store_true",
        help="Skip image downloads.",
    )
    return parser.parse_args()


def get_apify_token(cli_token: str | None) -> str:
    """Load the Apify API token from CLI, environment, or interactive prompt."""
    if cli_token:
        return cli_token

    env_token = os.environ.get("APIFY_TOKEN")
    if env_token:
        return env_token

    prompted_token = getpass.getpass("Enter your Apify API token: ").strip()
    if prompted_token:
        return prompted_token

    print(
        "Apify API token is required. "
        "Get your token from https://console.apify.com -> Settings -> API & Integrations",
        file=sys.stderr,
    )
    sys.exit(1)


def extract_keywords_from_file(path: str) -> list[str]:
    """Extract keywords from a .txt or .json file."""
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"Keywords file does not exist: {file_path}")

    suffix = file_path.suffix.lower()
    if suffix == ".txt":
        return [
            line.strip()
            for line in file_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    if suffix == ".json":
        data = json.loads(file_path.read_text(encoding="utf-8"))
        if not isinstance(data, list) or not all(isinstance(item, str) for item in data):
            raise ValueError("JSON keywords file must contain a list of strings.")
        return data

    raise ValueError("Keywords file must have a .txt or .json extension.")


def search_boards(keyword: str, token: str, limit: int) -> list[dict]:
    """Search Pinterest boards for a keyword using the Apify actor endpoint."""
    url = (
        "https://api.apify.com/v2/acts/"
        "fatihtahta~pinterest-scraper-search/run-sync-get-dataset-items"
    )
    payload = {"queries": [keyword], "type": "boards", "limit": limit}

    try:
        response = requests.post(
            f"{url}?token={token}",
            json=payload,
            timeout=90,
        )
        response.raise_for_status()
    except RequestException as error:
        print(f"[warn] Apify request failed for '{keyword}': {error}")
        return []

    data = response.json()
    return data if isinstance(data, list) else []


def fetch_board_pins(board_url: str, token: str, limit: int) -> list[dict]:
    """Fetch pins from a board URL using the board-focused Apify actor."""
    url = (
        "https://api.apify.com/v2/acts/"
        "dltik~pinterest-scraper/run-sync-get-dataset-items"
    )
    payload = {"mode": "board", "inputs": [board_url], "maxResults": limit}

    try:
        response = requests.post(
            f"{url}?token={token}",
            json=payload,
            timeout=90,
        )
        response.raise_for_status()
    except RequestException as error:
        print(f"[warn] Apify request failed for '{board_url}': {error}")
        return []

    data = response.json()
    return data if isinstance(data, list) else []


def normalize_board(raw: dict, keyword: str) -> dict:
    """Normalize actor output into a stable board structure."""
    board_data = raw.get("board") if isinstance(raw.get("board"), dict) else {}
    creator_data = raw.get("creator") if isinstance(raw.get("creator"), dict) else {}

    return {
        "keyword": keyword,
        "title": raw.get("title")
        or raw.get("name")
        or raw.get("boardName")
        or board_data.get("name"),
        "url": raw.get("url") or raw.get("link") or raw.get("boardUrl"),
        "description": raw.get("description")
        or raw.get("desc")
        or raw.get("boardDescription")
        or board_data.get("description")
        or board_data.get("desc"),
        "pin_count": raw.get("pinCount")
        or raw.get("pin_count")
        or raw.get("numPins")
        or raw.get("totalPins")
        or raw.get("boardPinCount")
        or board_data.get("pinCount")
        or board_data.get("pin_count")
        or board_data.get("numPins")
        or board_data.get("totalPins")
        or 0,
        "owner": raw.get("username")
        or raw.get("owner")
        or raw.get("creator")
        or creator_data.get("username")
        or creator_data.get("full_name"),
        "raw": raw,
    }


def score_board(board: dict, keyword: str) -> float:
    """Score a normalized board based on keyword overlap and simple heuristics."""
    keyword_words = set(re.findall(r"\b[a-z]{3,}\b", keyword.lower()))
    board_text = f"{board.get('title') or ''} {board.get('description') or ''}"
    board_words = set(re.findall(r"\b[a-z]{3,}\b", board_text.lower()))

    if not keyword_words:
        score = 0.0
    else:
        overlap = keyword_words & board_words
        score = len(overlap) / len(keyword_words)

    if "/ideas/" in str(board.get("url") or ""):
        score *= 0.3

    try:
        if int(board.get("pin_count") or 0) >= 10:
            score += 0.1
    except (TypeError, ValueError):
        pass

    return round(min(score, 1.0), 3)


def shortlist_boards(
    keywords: list[str],
    token: str,
    boards_per_keyword: int,
    min_score: float,
) -> dict[str, list[dict]]:
    """Search, normalize, score, and filter boards for each keyword."""
    shortlisted: dict[str, list[dict]] = {}

    for keyword in keywords:
        print(f"Searching Pinterest boards for: '{keyword}'...")
        raw_boards = search_boards(keyword=keyword, token=token, limit=boards_per_keyword)

        scored_boards: list[dict] = []
        for raw_board in raw_boards:
            board = normalize_board(raw=raw_board, keyword=keyword)
            board["score"] = score_board(board=board, keyword=keyword)
            if board["score"] >= min_score:
                scored_boards.append(board)

        scored_boards.sort(key=lambda item: item["score"], reverse=True)
        shortlisted[keyword] = scored_boards
        print(f"  -> {len(scored_boards)} relevant board(s) kept (of {len(raw_boards)} found)")

    return shortlisted


def extract_image_url(pin: dict) -> str | None:
    """Extract the first usable direct image URL from a pin payload."""
    candidates = [
        pin.get("image_url"),
        pin.get("image"),
        pin.get("media_url"),
    ]

    for candidate in candidates:
        if candidate and str(candidate).startswith("http"):
            return str(candidate)

    return None


def download_image(image_url: str, save_path: Path) -> bool:
    """Download an image to disk without crashing the full run on failures."""
    try:
        with requests.get(image_url, stream=True, timeout=30) as response:
            response.raise_for_status()
            save_path.parent.mkdir(parents=True, exist_ok=True)
            with save_path.open("wb") as file_handle:
                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:
                        file_handle.write(chunk)
        return True
    except (OSError, RequestException) as error:
        print(f"[warn] Failed to download {image_url}: {error}")
        return False


def sanitize_folder_name(name: str) -> str:
    """Convert a board name into a Windows-safe folder name."""
    cleaned = re.sub(r"[^A-Za-z0-9 _]+", "", name)
    cleaned = cleaned.replace(" ", "_").lower()
    cleaned = cleaned[:60]
    return cleaned or "untitled_board"


def save_shortlisted_boards(shortlisted_boards: dict[str, list[dict]], output_path: Path) -> None:
    """Save shortlisted boards to JSON without raw payloads."""
    cleaned: dict[str, list[dict]] = {}
    for keyword, boards in shortlisted_boards.items():
        cleaned[keyword] = [
            {key: value for key, value in board.items() if key != "raw"}
            for board in boards
        ]

    output_path.write_text(
        json.dumps(cleaned, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def download_board_images(
    shortlisted: dict[str, list[dict]],
    token: str,
    output_dir: Path,
    max_images: int,
    images_per_board: int | None,
) -> dict:
    """Download images from unique shortlisted boards up to the global limit."""
    unique_boards: list[dict] = []
    seen_urls: set[str] = set()
    failures: list[dict[str, str]] = []

    for boards in shortlisted.values():
        for board in boards:
            board_url = str(board.get("url") or "").strip()
            if not board_url or board_url in seen_urls:
                continue
            seen_urls.add(board_url)
            unique_boards.append(board)

    if not unique_boards:
        return {
            "total_downloaded": 0,
            "boards_processed": 0,
            "failed": failures,
        }

    per_board_limit = images_per_board
    if per_board_limit is None:
        per_board_limit = max(1, max_images // len(unique_boards))

    total_downloaded = 0
    boards_processed = 0
    images_root = output_dir / "images"
    stop_downloads = False

    for board in unique_boards:
        if stop_downloads:
            break

        board_url = str(board.get("url") or "").strip()
        board_title = str(board.get("title") or "untitled_board")
        pins = fetch_board_pins(board_url=board_url, token=token, limit=per_board_limit)
        boards_processed += 1

        if not pins:
            failures.append({"url": board_url, "reason": "No pins returned for board."})
            continue

        board_folder = images_root / sanitize_folder_name(board_title)
        saved_for_board = 0

        for pin in pins:
            if total_downloaded >= max_images:
                stop_downloads = True
                break
            if saved_for_board >= per_board_limit:
                break

            image_url = extract_image_url(pin)
            if not image_url:
                failures.append({"url": board_url, "reason": "Pin missing valid image URL."})
                if pin.get("is_video") is True:
                    print(f"[warn] Skipping video pin without usable image URL from board: {board_url}")
                continue

            file_name = f"pin_{saved_for_board + 1:03d}.jpg"
            save_path = board_folder / file_name
            if download_image(image_url=image_url, save_path=save_path):
                total_downloaded += 1
                saved_for_board += 1
                relative_path = save_path.relative_to(output_dir)
                print(f"[{total_downloaded}/{max_images}] Saved: {relative_path}")
                time.sleep(0.5)
            else:
                failures.append({"url": image_url, "reason": "Image download failed."})

        if total_downloaded >= max_images:
            stop_downloads = True

    return {
        "total_downloaded": total_downloaded,
        "boards_processed": boards_processed,
        "failed": failures,
    }


def print_shortlist_summary(shortlisted_boards: dict[str, list[dict]]) -> None:
    """Print a simple summary table of shortlisted boards."""
    headers = ("Keyword", "Board Title", "Score", "Pin Count")
    rows: list[tuple[str, str, str, str]] = []

    for keyword, boards in shortlisted_boards.items():
        for board in boards:
            rows.append(
                (
                    keyword,
                    str(board.get("title") or ""),
                    f"{float(board.get('score', 0.0)):.3f}",
                    str(board.get("pin_count") or 0),
                )
            )

    print()
    if not rows:
        print("No shortlisted boards met the minimum score.")
        return

    widths = [
        max(len(headers[index]), max(len(row[index]) for row in rows))
        for index in range(len(headers))
    ]

    header_line = " | ".join(
        headers[index].ljust(widths[index]) for index in range(len(headers))
    )
    separator_line = "-+-".join("-" * widths[index] for index in range(len(headers)))
    print(header_line)
    print(separator_line)
    for row in rows:
        print(" | ".join(row[index].ljust(widths[index]) for index in range(len(row))))


def main() -> None:
    """Run the CLI flow for keyword loading, board shortlisting, and output setup."""
    args = parse_args()
    token = get_apify_token(args.token)
    keywords = extract_keywords_from_file(args.keywords)

    output_dir = Path(args.output_dir)
    images_dir = output_dir / "images"
    output_dir.mkdir(parents=True, exist_ok=True)
    images_dir.mkdir(parents=True, exist_ok=True)

    print(f"Loaded {len(keywords)} keywords: {keywords}")
    if token:
        print("Token loaded successfully (not shown for security)")
    print(f"Output directory ready at: {output_dir.resolve()}")

    shortlisted_boards = shortlist_boards(
        keywords=keywords,
        token=token,
        boards_per_keyword=args.boards_per_keyword,
        min_score=args.min_score,
    )
    shortlist_path = output_dir / "shortlisted_boards.json"
    save_shortlisted_boards(shortlisted_boards, shortlist_path)
    print(f"Shortlisted boards saved to: {shortlist_path.resolve()}")
    print_shortlist_summary(shortlisted_boards)

    total_boards_shortlisted = sum(len(boards) for boards in shortlisted_boards.values())
    download_summary = {
        "total_downloaded": 0,
        "boards_processed": 0,
        "failed": [],
    }

    if args.skip_download:
        print("Skipped image download (--skip-download flag set).")
    else:
        download_summary = download_board_images(
            shortlisted=shortlisted_boards,
            token=token,
            output_dir=output_dir,
            max_images=args.max_images,
            images_per_board=args.images_per_board,
        )

    print()
    print("Final summary:")
    print(f"Total keywords processed: {len(keywords)}")
    print(f"Total boards shortlisted: {total_boards_shortlisted}")
    print(f"Total images downloaded: {download_summary['total_downloaded']}")
    print(f"Output folder path: {output_dir.resolve()}")
    if download_summary["failed"]:
        print("Failures:")
        for failure in download_summary["failed"]:
            print(f"  - {failure['url']}: {failure['reason']}")


if __name__ == "__main__":
    main()
