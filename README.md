# Pinterest Board Manager

`pinterest_board_manager.py` runs the early Pinterest sourcing workflow in one pass:

1. load extracted keywords from a `.txt` or `.json` file
2. search Pinterest boards through the Apify Pinterest board-search actor
3. score and shortlist the most relevant boards per keyword
4. optionally download images from those shortlisted boards with a separate pin-scraping actor

This project is designed for a keyword list that may have come from a PDF extraction step upstream, but the CLI itself expects a prepared keywords file as input.

## Installation

Install the Python dependency:

```bash
pip install -r requirements.txt
```

## GUI Usage

For development, run the desktop app directly:

```bash
python pinterest_gui.py
```

The GUI lets you paste keywords directly, enter your Apify token, run the shortlist/download workflow in the background, and review results in the `Progress Log`, `Shortlisted Boards`, and `Downloaded Images` tabs.

Screenshot placeholder: add a GUI screenshot here after validating the desktop flow on a machine with a working local Python installation.

### Build Windows EXE

To package the GUI as a Windows executable, run:

```bat
build_exe.bat
```

This calls:

```bat
pyinstaller --onefile --windowed --name PinterestBoardManager pinterest_gui.py
```

After the build completes, launch:

```text
dist/PinterestBoardManager.exe
```

### GUI Troubleshooting

If the built `.exe` fails to find `CustomTkinter` theme assets, rebuild with:

```bat
pyinstaller --onefile --windowed --collect-all customtkinter --name PinterestBoardManager pinterest_gui.py
```

## Apify Token Setup

The tool needs an Apify API token to search boards and fetch pins. It supports three token-loading methods, in this priority order:

1. `--token` flag
2. `APIFY_TOKEN` environment variable
3. interactive prompt if neither of the above is provided

Get your token from `https://console.apify.com -> Settings -> API & Integrations`.

### Method 1: `--token` flag

Pass the token directly on the command line:

```bash
python pinterest_board_manager.py --keywords keywords.txt --token YOUR_APIFY_TOKEN --skip-download
```

### Method 2: `APIFY_TOKEN` environment variable

You can set the token in your current terminal session:

```powershell
set APIFY_TOKEN=YOUR_APIFY_TOKEN
python pinterest_board_manager.py --keywords keywords.txt --skip-download
```

You can also create a local `.env` file and load it with a helper such as `python-dotenv` in your own workflow. This repository includes `.env.example` as a template:

```env
APIFY_TOKEN=your_token_here
```

Note: the current script does not load `.env` automatically by itself. If you want `.env` loading, use a helper tool or export the variable before running the script.

### Method 3: interactive prompt

If you do not pass `--token` and `APIFY_TOKEN` is not set, the script prompts securely:

```text
Enter your Apify API token:
```

The token is never printed back to the console.

## Actor Strategy

This project intentionally uses two different Apify actors:

- Board discovery uses `fatihtahta/pinterest-scraper-search`
- Image downloading from shortlisted boards uses `dltik/pinterest-scraper`

Reason: during testing, `fatihtahta/pinterest-scraper-search` was reliable for keyword-based board discovery, but its full board pin-listing mode for `startUrls` was found to be unreliable and often returned no usable items. The `dltik/pinterest-scraper` actor was verified to return real board pins for the download step, so the script uses that actor specifically when fetching downloadable images from a board URL.

## CLI Flags

| Flag | Default | Required | Description |
| --- | --- | --- | --- |
| `--keywords <path>` | none | Yes | Path to a `.txt` file with one keyword per line, or a `.json` file containing a list of strings. |
| `--token <str>` | `None` | No | Optional Apify API token. Overrides `APIFY_TOKEN` if provided. |
| `--boards-per-keyword <int>` | `5` | No | Maximum number of board search results requested from Apify for each keyword. |
| `--min-score <float>` | `0.15` | No | Minimum relevance score required for a board to stay in the shortlist. |
| `--max-images <int>` | `100` | No | Global cap on how many images the downloader will save across all shortlisted boards. |
| `--images-per-board <int>` | `None` | No | Optional per-board cap. If omitted, the script calculates `max(1, max_images // unique_boards)`. |
| `--output-dir <path>` | `./pinterest_output` | No | Base output folder for shortlist JSON and downloaded images. |
| `--skip-download` | `False` | No | Skip the image download phase and only search/score/save shortlisted boards. |

## Example Commands

Dry run, search and shortlist only:

```bash
python pinterest_board_manager.py --keywords keywords.txt --skip-download
```

Small test run to control Apify usage:

```bash
python pinterest_board_manager.py --keywords keywords.txt --max-images 10
```

Fuller run with a higher download cap:

```bash
python pinterest_board_manager.py --keywords keywords.txt --max-images 100
```

## Output Structure

Default output directory:

```text
pinterest_output/
  shortlisted_boards.json
  images/
    board_name_one/
      pin_001.jpg
      pin_002.jpg
    another_board/
      pin_001.jpg
```

### `shortlisted_boards.json`

The shortlist file is pretty-printed JSON keyed by keyword. Each keyword maps to a list of shortlisted boards.

Example shape:

```json
{
  "home decor": [
    {
      "keyword": "home decor",
      "title": "Modern Home Decor Ideas",
      "url": "https://www.pinterest.com/example/modern-home-decor/",
      "description": "Decor inspiration for living rooms and small spaces.",
      "pin_count": 128,
      "owner": "example_account",
      "score": 0.6
    }
  ]
}
```

The raw Apify board payload is kept in memory during execution for downstream processing, but it is intentionally removed before writing `shortlisted_boards.json` so the saved file stays readable and does not include unnecessary API payload data.

### `images/` folder

Downloaded images are grouped by sanitized board title:

- folder names are lowercased
- spaces become underscores
- unsupported characters are removed
- names are truncated to 60 characters for Windows safety

Files are saved as sequential `.jpg` names such as `pin_001.jpg`, `pin_002.jpg`, and so on.

## Cost Note

Apify usage is not free at scale. Users are charged based on actor usage and returned results, so keep runs small while testing.

Use these flags to control cost:

- `--boards-per-keyword` to reduce how many board results are searched per keyword
- `--max-images` to limit total image downloads and downstream pin fetches

This matters especially on free or trial Apify accounts. Start with small values, verify the output quality, then increase limits only when necessary.
