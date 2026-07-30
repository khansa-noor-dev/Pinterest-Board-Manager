"""CustomTkinter GUI for the Pinterest board manager."""

from __future__ import annotations

import io
import os
import queue
import threading
import tkinter.filedialog as filedialog
import tkinter.messagebox as messagebox
import traceback
import webbrowser
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import customtkinter as ctk
import keyring
from keyring.errors import KeyringError
from PIL import Image

from pinterest_board_manager import (
    download_board_images,
    download_image,
    extract_image_url,
    extract_keywords_from_file,
    fetch_board_pins,
    get_apify_token,
    normalize_board,
    sanitize_folder_name,
    save_shortlisted_boards,
    score_board,
    search_boards,
    shortlist_boards,
)


KEYRING_SERVICE = "pinterest_board_manager"
KEYRING_USERNAME = "apify_token"
OUTPUT_DIR = Path("./pinterest_output")
ICON_PATH = Path("./icon.ico")
MAX_THUMBNAILS = 60


class QueueWriter(io.TextIOBase):
    """Route streamed text into the GUI log queue."""

    def __init__(self, log_queue: queue.Queue[tuple[str, object]], level: str) -> None:
        self.log_queue = log_queue
        self.level = level
        self._buffer = ""

    def write(self, text: str) -> int:
        if not text:
            return 0

        self._buffer += text
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            self.log_queue.put((self.level, line))
        return len(text)

    def flush(self) -> None:
        if self._buffer:
            self.log_queue.put((self.level, self._buffer))
            self._buffer = ""


class PinterestBoardManagerApp(ctk.CTk):
    """Desktop UI shell for running the Pinterest board workflow."""

    def __init__(self) -> None:
        super().__init__()

        self.title("Pinterest Board Manager")
        self.geometry("900x700")
        self.minsize(900, 700)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self.log_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self.worker_thread: threading.Thread | None = None
        self.thumbnail_images: list[ctk.CTkImage] = []
        self.latest_output_dir = OUTPUT_DIR
        self.latest_shortlisted_boards: dict[str, list[dict]] = {}
        self.latest_image_paths: list[Path] = []

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self._build_sidebar()
        self._build_main_area()
        self._set_window_icon()
        self._load_saved_token()
        self.after(100, self._process_log_queue)

    def _build_sidebar(self) -> None:
        self.sidebar = ctk.CTkFrame(self, width=280, corner_radius=0)
        self.sidebar.grid(row=0, column=0, sticky="nsw")
        self.sidebar.grid_propagate(False)
        self.sidebar.grid_columnconfigure(0, weight=1)
        self.sidebar.grid_rowconfigure(13, weight=1)

        self.keywords_label = ctk.CTkLabel(
            self.sidebar,
            text="Keywords (one per line)",
            anchor="w",
        )
        self.keywords_label.grid(row=0, column=0, padx=20, pady=(20, 8), sticky="ew")

        self.keywords_textbox = ctk.CTkTextbox(self.sidebar, height=180)
        self.keywords_textbox.grid(row=1, column=0, padx=20, pady=(0, 10), sticky="nsew")

        self.load_file_button = ctk.CTkButton(
            self.sidebar,
            text="Load from .txt/.json file",
            command=self._load_keywords_from_file,
        )
        self.load_file_button.grid(row=2, column=0, padx=20, pady=(0, 16), sticky="ew")

        self.token_label = ctk.CTkLabel(self.sidebar, text="Apify API Token", anchor="w")
        self.token_label.grid(row=3, column=0, padx=20, pady=(0, 8), sticky="ew")

        self.token_entry = ctk.CTkEntry(self.sidebar, show="*")
        self.token_entry.grid(row=4, column=0, padx=20, pady=(0, 8), sticky="ew")

        self.remember_token_var = ctk.BooleanVar(value=False)
        self.remember_token_checkbox = ctk.CTkCheckBox(
            self.sidebar,
            text="Remember token",
            variable=self.remember_token_var,
        )
        self.remember_token_checkbox.grid(row=5, column=0, padx=20, pady=(0, 16), sticky="w")

        self.boards_label = ctk.CTkLabel(self.sidebar, text="Boards per keyword", anchor="w")
        self.boards_label.grid(row=6, column=0, padx=20, pady=(0, 6), sticky="ew")

        self.boards_entry = ctk.CTkEntry(self.sidebar, width=120)
        self.boards_entry.grid(row=7, column=0, padx=20, pady=(0, 12), sticky="w")
        self.boards_entry.insert(0, "5")

        self.score_label = ctk.CTkLabel(self.sidebar, text="Min relevance score", anchor="w")
        self.score_label.grid(row=8, column=0, padx=20, pady=(0, 6), sticky="ew")

        self.score_entry = ctk.CTkEntry(self.sidebar, width=120)
        self.score_entry.grid(row=9, column=0, padx=20, pady=(0, 12), sticky="w")
        self.score_entry.insert(0, "0.15")

        self.max_images_label = ctk.CTkLabel(self.sidebar, text="Max total images", anchor="w")
        self.max_images_label.grid(row=10, column=0, padx=20, pady=(0, 6), sticky="ew")

        self.max_images_entry = ctk.CTkEntry(self.sidebar, width=120)
        self.max_images_entry.grid(row=11, column=0, padx=20, pady=(0, 12), sticky="w")
        self.max_images_entry.insert(0, "100")

        self.skip_download_var = ctk.BooleanVar(value=False)
        self.skip_download_checkbox = ctk.CTkCheckBox(
            self.sidebar,
            text="Skip image download (boards only)",
            variable=self.skip_download_var,
        )
        self.skip_download_checkbox.grid(row=12, column=0, padx=20, pady=(0, 12), sticky="w")

        self.error_label = ctk.CTkLabel(self.sidebar, text="", text_color="#ff6b6b", anchor="w")
        self.error_label.grid(row=13, column=0, padx=20, pady=(0, 12), sticky="ew")

        self.progress_bar = ctk.CTkProgressBar(self.sidebar, mode="indeterminate")
        self.progress_bar.grid(row=14, column=0, padx=20, pady=(0, 12), sticky="ew")
        self.progress_bar.stop()
        self.progress_bar.set(0)

        self.run_button = ctk.CTkButton(
            self.sidebar,
            text="Run",
            height=44,
            command=self._on_run,
        )
        self.run_button.grid(row=15, column=0, padx=20, pady=(0, 20), sticky="sew")

    def _build_main_area(self) -> None:
        self.main_frame = ctk.CTkFrame(self)
        self.main_frame.grid(row=0, column=1, padx=20, pady=20, sticky="nsew")
        self.main_frame.grid_columnconfigure(0, weight=1)
        self.main_frame.grid_rowconfigure(0, weight=1)

        self.tabview = ctk.CTkTabview(self.main_frame)
        self.tabview.grid(row=0, column=0, padx=16, pady=16, sticky="nsew")

        self.progress_tab = self.tabview.add("Progress Log")
        self.boards_tab = self.tabview.add("Shortlisted Boards")
        self.images_tab = self.tabview.add("Downloaded Images")

        self.progress_tab.grid_columnconfigure(0, weight=1)
        self.progress_tab.grid_rowconfigure(0, weight=1)

        self.boards_tab.grid_columnconfigure(0, weight=1)
        self.boards_tab.grid_rowconfigure(0, weight=1)

        self.images_tab.grid_columnconfigure(0, weight=1)
        self.images_tab.grid_rowconfigure(1, weight=1)

        self.log_textbox = ctk.CTkTextbox(self.progress_tab)
        self.log_textbox.grid(row=0, column=0, padx=12, pady=12, sticky="nsew")
        self.log_textbox.configure(state="disabled")
        if hasattr(self.log_textbox, "_textbox"):
            self.log_textbox._textbox.tag_configure("error", foreground="#ff6b6b")

        self.boards_container = ctk.CTkScrollableFrame(self.boards_tab)
        self.boards_container.grid(row=0, column=0, padx=12, pady=12, sticky="nsew")
        self.boards_container.grid_columnconfigure(0, weight=1)

        self.images_header = ctk.CTkFrame(self.images_tab, fg_color="transparent")
        self.images_header.grid(row=0, column=0, padx=12, pady=(12, 0), sticky="ew")
        self.images_header.grid_columnconfigure(0, weight=1)

        self.output_folder_button = ctk.CTkButton(
            self.images_header,
            text="Open output folder",
            width=160,
            command=self._open_output_folder,
        )
        self.output_folder_button.grid(row=0, column=0, sticky="w")

        self.images_note_label = ctk.CTkLabel(self.images_header, text="", anchor="w")
        self.images_note_label.grid(row=1, column=0, pady=(8, 0), sticky="ew")

        self.images_container = ctk.CTkScrollableFrame(self.images_tab)
        self.images_container.grid(row=1, column=0, padx=12, pady=12, sticky="nsew")

        self._render_boards_placeholder("No results yet - click Run")
        self._render_images_placeholder("No results yet - click Run")

    def _set_window_icon(self) -> None:
        if not ICON_PATH.exists():
            return

        try:
            self.iconbitmap(str(ICON_PATH.resolve()))
        except OSError:
            pass

    def _load_saved_token(self) -> None:
        try:
            saved_token = keyring.get_password(KEYRING_SERVICE, KEYRING_USERNAME)
        except KeyringError:
            return

        if saved_token:
            self.token_entry.insert(0, saved_token)
            self.remember_token_var.set(True)

    def _load_keywords_from_file(self) -> None:
        selected_path = filedialog.askopenfilename(
            title="Select keywords file",
            filetypes=[
                ("Text and JSON files", "*.txt *.json"),
                ("Text files", "*.txt"),
                ("JSON files", "*.json"),
                ("All files", "*.*"),
            ],
        )
        if not selected_path:
            return

        try:
            keywords = extract_keywords_from_file(selected_path)
        except (FileNotFoundError, OSError, ValueError) as error:
            self.error_label.configure(text=str(error))
            return

        self.keywords_textbox.delete("1.0", "end")
        self.keywords_textbox.insert("1.0", "\n".join(keywords))
        self.error_label.configure(text="")

    def _collect_settings(self) -> dict[str, object]:
        keywords = [
            line.strip()
            for line in self.keywords_textbox.get("1.0", "end").splitlines()
            if line.strip()
        ]

        return {
            "keywords": keywords,
            "token": self.token_entry.get().strip(),
            "boards_per_keyword": int(self.boards_entry.get().strip()),
            "min_relevance_score": float(self.score_entry.get().strip()),
            "max_total_images": int(self.max_images_entry.get().strip()),
            "skip_image_download": self.skip_download_var.get(),
            "remember_token": self.remember_token_var.get(),
        }

    def _append_log_line(self, message: str, level: str = "info") -> None:
        self.log_textbox.configure(state="normal")
        if level == "error" and hasattr(self.log_textbox, "_textbox"):
            self.log_textbox._textbox.insert("end", f"{message}\n", ("error",))
        else:
            self.log_textbox.insert("end", f"{message}\n")
        self.log_textbox.see("end")
        self.log_textbox.configure(state="disabled")

    def _clear_log(self) -> None:
        self.log_textbox.configure(state="normal")
        self.log_textbox.delete("1.0", "end")
        self.log_textbox.configure(state="disabled")

    def _clear_container(self, widget: ctk.CTkScrollableFrame) -> None:
        for child in widget.winfo_children():
            child.destroy()

    def _render_boards_placeholder(self, message: str) -> None:
        self._clear_container(self.boards_container)
        placeholder = ctk.CTkLabel(
            self.boards_container,
            text=message,
            text_color="gray70",
        )
        placeholder.grid(row=0, column=0, padx=12, pady=24, sticky="w")

    def _render_images_placeholder(self, message: str) -> None:
        self._clear_container(self.images_container)
        self.images_note_label.configure(text="")
        placeholder = ctk.CTkLabel(
            self.images_container,
            text=message,
            text_color="gray70",
        )
        placeholder.grid(row=0, column=0, padx=12, pady=24, sticky="w")

    def _open_url(self, url: str) -> None:
        webbrowser.open(url)

    def _open_output_folder(self) -> None:
        try:
            os.startfile(str(self.latest_output_dir))
        except OSError as error:
            self._append_log_line(f"Could not open output folder: {error}", level="error")

    def _populate_boards_tab(self, shortlisted_boards: dict[str, list[dict]]) -> None:
        self._clear_container(self.boards_container)
        self.boards_container.grid_columnconfigure(0, weight=1)

        if not shortlisted_boards or all(not boards for boards in shortlisted_boards.values()):
            self._render_boards_placeholder("No shortlisted boards yet - click Run")
            return

        row_index = 0
        for keyword, boards in shortlisted_boards.items():
            header = ctk.CTkLabel(
                self.boards_container,
                text=keyword,
                font=ctk.CTkFont(size=16, weight="bold"),
                anchor="w",
            )
            header.grid(row=row_index, column=0, padx=8, pady=(8, 6), sticky="ew")
            row_index += 1

            if not boards:
                empty_label = ctk.CTkLabel(
                    self.boards_container,
                    text="No boards met the minimum score.",
                    text_color="gray70",
                    anchor="w",
                )
                empty_label.grid(row=row_index, column=0, padx=24, pady=(0, 12), sticky="ew")
                row_index += 1
                continue

            for board in boards:
                card = ctk.CTkFrame(self.boards_container)
                card.grid(row=row_index, column=0, padx=18, pady=(0, 10), sticky="ew")
                card.grid_columnconfigure(0, weight=1)

                title = str(board.get("title") or "Untitled board")
                score = f"{float(board.get('score', 0.0)):.3f}"
                pin_count = str(board.get("pin_count") or 0)
                url = str(board.get("url") or "").strip()

                title_label = ctk.CTkLabel(
                    card,
                    text=title,
                    font=ctk.CTkFont(size=14, weight="bold"),
                    anchor="w",
                )
                title_label.grid(row=0, column=0, padx=12, pady=(10, 4), sticky="ew")

                meta_label = ctk.CTkLabel(
                    card,
                    text=(
                        f"Keyword: {keyword}    "
                        f"Relevance score: {score}    "
                        f"Pin count: {pin_count}"
                    ),
                    anchor="w",
                    text_color="gray75",
                )
                meta_label.grid(row=1, column=0, padx=12, pady=(0, 6), sticky="ew")

                if url:
                    link_button = ctk.CTkButton(
                        card,
                        text=url,
                        fg_color="transparent",
                        hover_color=("gray20", "gray25"),
                        text_color="#69a7ff",
                        anchor="w",
                        command=lambda target=url: self._open_url(target),
                    )
                    link_button.grid(row=2, column=0, padx=8, pady=(0, 10), sticky="ew")

                row_index += 1

    def _collect_downloaded_images(self, output_dir: Path) -> list[Path]:
        images_root = output_dir / "images"
        if not images_root.exists():
            return []

        image_paths: list[Path] = []
        for extension in ("*.jpg", "*.jpeg", "*.png", "*.webp"):
            image_paths.extend(images_root.rglob(extension))
        image_paths.sort()
        return image_paths

    def _populate_images_tab(
        self,
        image_paths: list[Path],
        *,
        skip_download: bool = False,
    ) -> None:
        self._clear_container(self.images_container)
        self.thumbnail_images = []

        if not image_paths:
            if skip_download:
                self._render_images_placeholder("Image download was skipped for this run")
            else:
                self._render_images_placeholder("No images were downloaded for this run")
            return

        shown_paths = image_paths[:MAX_THUMBNAILS]
        if len(image_paths) > MAX_THUMBNAILS:
            self.images_note_label.configure(
                text=f"(showing first {MAX_THUMBNAILS} of {len(image_paths)})"
            )
        else:
            self.images_note_label.configure(text=f"Showing {len(image_paths)} image(s)")

        columns = 4
        for column in range(columns):
            self.images_container.grid_columnconfigure(column, weight=1)

        for index, image_path in enumerate(shown_paths):
            row = index // columns
            column = index % columns

            thumb_frame = ctk.CTkFrame(self.images_container)
            thumb_frame.grid(row=row, column=column, padx=8, pady=8, sticky="n")
            thumb_frame.grid_columnconfigure(0, weight=1)

            try:
                with Image.open(image_path) as source_image:
                    preview = source_image.copy()
                preview.thumbnail((120, 120))
                thumb = ctk.CTkImage(light_image=preview, dark_image=preview, size=(120, 120))
                self.thumbnail_images.append(thumb)
                image_label = ctk.CTkLabel(thumb_frame, text="", image=thumb)
                image_label.grid(row=0, column=0, padx=10, pady=(10, 6))
            except OSError as error:
                image_label = ctk.CTkLabel(
                    thumb_frame,
                    text=f"Could not load image\n{error}",
                    text_color="#ff6b6b",
                    justify="center",
                )
                image_label.grid(row=0, column=0, padx=10, pady=(10, 6))

            folder_name = image_path.parent.name
            caption = ctk.CTkLabel(
                thumb_frame,
                text=folder_name,
                font=ctk.CTkFont(size=11),
                text_color="gray75",
                wraplength=120,
                justify="center",
            )
            caption.grid(row=1, column=0, padx=8, pady=(0, 10))

    def _apply_run_results(self, result: dict[str, object]) -> None:
        self.latest_output_dir = Path(str(result["output_dir"]))
        self.latest_shortlisted_boards = dict(result["shortlisted_boards"])
        self.latest_image_paths = list(result["image_paths"])

        self._populate_boards_tab(self.latest_shortlisted_boards)
        self._populate_images_tab(
            self.latest_image_paths,
            skip_download=bool(result.get("skip_download", False)),
        )

    def _process_log_queue(self) -> None:
        while True:
            try:
                level, payload = self.log_queue.get_nowait()
            except queue.Empty:
                break

            if level == "done":
                self.progress_bar.stop()
                self.progress_bar.set(0)
                self.run_button.configure(state="normal")
                self.worker_thread = None
                continue

            if level == "result":
                self._apply_run_results(payload)  # type: ignore[arg-type]
                continue

            self._append_log_line(str(payload), level=level)

        self.after(100, self._process_log_queue)

    def _run_pipeline(self, settings: dict[str, object]) -> None:
        stdout_writer = QueueWriter(self.log_queue, level="info")
        stderr_writer = QueueWriter(self.log_queue, level="error")

        try:
            with redirect_stdout(stdout_writer), redirect_stderr(stderr_writer):
                keywords = list(settings["keywords"])
                token = str(settings["token"])
                boards_per_keyword = int(settings["boards_per_keyword"])
                min_score = float(settings["min_relevance_score"])
                max_images = int(settings["max_total_images"])
                skip_download = bool(settings["skip_image_download"])

                output_dir = OUTPUT_DIR
                images_dir = output_dir / "images"
                output_dir.mkdir(parents=True, exist_ok=True)
                images_dir.mkdir(parents=True, exist_ok=True)

                print(f"Loaded {len(keywords)} keywords: {keywords}")
                print("Token loaded successfully (not shown for security)")
                print(f"Output directory ready at: {output_dir.resolve()}")

                shortlisted_boards = shortlist_boards(
                    keywords=keywords,
                    token=token,
                    boards_per_keyword=boards_per_keyword,
                    min_score=min_score,
                )

                shortlist_path = output_dir / "shortlisted_boards.json"
                save_shortlisted_boards(shortlisted_boards, shortlist_path)
                print(f"Shortlisted boards saved to: {shortlist_path.resolve()}")

                total_boards_shortlisted = sum(
                    len(boards) for boards in shortlisted_boards.values()
                )
                download_summary = {
                    "total_downloaded": 0,
                    "boards_processed": 0,
                    "failed": [],
                }

                if skip_download:
                    print("Skipped image download (--skip-download flag set).")
                else:
                    download_summary = download_board_images(
                        shortlisted=shortlisted_boards,
                        token=token,
                        output_dir=output_dir,
                        max_images=max_images,
                        images_per_board=None,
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

                image_paths = self._collect_downloaded_images(output_dir) if not skip_download else []
                self.log_queue.put(
                    (
                        "result",
                        {
                            "output_dir": output_dir,
                            "shortlisted_boards": shortlisted_boards,
                            "image_paths": image_paths,
                            "skip_download": skip_download,
                        },
                    )
                )

        except Exception as error:
            self.log_queue.put(("error", f"ERROR: {error}"))
            for line in traceback.format_exc().strip().splitlines():
                self.log_queue.put(("error", line))
        finally:
            stdout_writer.flush()
            stderr_writer.flush()
            self.log_queue.put(("done", ""))

    def _on_run(self) -> None:
        if self.worker_thread and self.worker_thread.is_alive():
            return

        self.error_label.configure(text="")

        try:
            settings = self._collect_settings()
        except ValueError:
            self.error_label.configure(text="Numeric fields must contain valid numbers.")
            return

        if not settings["keywords"]:
            self.error_label.configure(text="Please enter at least one keyword.")
            return

        if not settings["token"]:
            self.error_label.configure(text="Please enter your Apify token.")
            return

        token = str(settings["token"])
        if settings["remember_token"]:
            try:
                keyring.set_password(KEYRING_SERVICE, KEYRING_USERNAME, token)
            except KeyringError as error:
                self.error_label.configure(text=f"Could not save token: {error}")
                return

        self._clear_log()
        self._render_boards_placeholder("No results yet - click Run")
        self._render_images_placeholder("No results yet - click Run")
        self.latest_shortlisted_boards = {}
        self.latest_image_paths = []
        self.run_button.configure(state="disabled")
        self.progress_bar.start()

        self.worker_thread = threading.Thread(
            target=self._run_pipeline,
            args=(settings,),
            daemon=True,
        )
        self.worker_thread.start()

    def _on_close(self) -> None:
        if self.worker_thread and self.worker_thread.is_alive():
            should_quit = messagebox.askyesno(
                "Quit Pinterest Board Manager",
                "A run is still in progress. Quit anyway?",
            )
            if not should_quit:
                return

        self.destroy()


def main() -> None:
    """Start the GUI application."""
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")

    _ = (
        search_boards,
        normalize_board,
        score_board,
        shortlist_boards,
        fetch_board_pins,
        extract_image_url,
        download_image,
        sanitize_folder_name,
        download_board_images,
        get_apify_token,
    )

    app = PinterestBoardManagerApp()
    app.mainloop()


if __name__ == "__main__":
    main()
