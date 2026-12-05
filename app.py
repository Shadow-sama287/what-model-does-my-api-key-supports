import argparse
import asyncio
import json
import os
import sys
import tempfile
import time
from typing import List, Dict, Tuple, Optional, Any
import httpx
from rich.markup import escape as escape_markup

from textual.app import App, ComposeResult
from textual.containers import Container, Horizontal, Vertical, Grid
from textual.screen import ModalScreen
from textual.widgets import Header, Footer, Input, Select, Button, Label, Checkbox, DataTable, ProgressBar, Static, RadioSet, RadioButton
from textual.binding import Binding
from textual.message import Message

from checker import APIKeyChecker, detect_provider, PROVIDER_MODELS
from exporter import SUPPORTED_FORMATS, export_report, normalize_format, swap_path_extension
from version import APP_NAME, APP_VERSION


def _is_dir_writable(path: str) -> bool:
    """Verify directory write access reliably (including Windows ACLs)."""
    try:
        with tempfile.TemporaryFile(dir=path):
            return True
    except Exception:
        return False


def get_app_dir() -> str:
    """Resolve the writable application directory for dev and frozen .exe runs."""
    if getattr(sys, "frozen", False):
        candidate = os.path.dirname(os.path.abspath(sys.executable))
    else:
        candidate = os.path.dirname(os.path.abspath(__file__))

    if _is_dir_writable(candidate):
        return candidate

    fallback_root = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    fallback_dir = os.path.join(fallback_root, APP_NAME)
    os.makedirs(fallback_dir, exist_ok=True)
    return fallback_dir


APP_DIR = get_app_dir()
HISTORY_FILE = os.path.join(APP_DIR, "keys_history.json")
REPORT_FILE = os.path.join(APP_DIR, "wmd_results.md")


def _configure_win_clipboard(user32, kernel32) -> None:
    """Declare explicit ctypes signatures to avoid 64-bit pointer truncation on Windows."""
    from ctypes import c_size_t, c_void_p
    from ctypes import wintypes

    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE

    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.restype = wintypes.HGLOBAL

def get_clipboard_text() -> str:
    """Reads text from Windows or fallback system clipboard."""
    try:
        import ctypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        _configure_win_clipboard(user32, kernel32)

        CF_TEXT = 1
        CF_UNICODETEXT = 13

        if user32.OpenClipboard(None):
            try:
                # Try Unicode text first
                handle = user32.GetClipboardData(CF_UNICODETEXT)
                if handle:
                    ptr = kernel32.GlobalLock(handle)
                    if ptr:
                        try:
                            return ctypes.wstring_at(ptr)
                        finally:
                            kernel32.GlobalUnlock(handle)

                # Try standard ASCII text fallback
                handle = user32.GetClipboardData(CF_TEXT)
                if handle:
                    ptr = kernel32.GlobalLock(handle)
                    if ptr:
                        try:
                            return ctypes.string_at(ptr).decode("ansi", errors="ignore")
                        finally:
                            kernel32.GlobalUnlock(handle)
            finally:
                user32.CloseClipboard()
    except Exception:
        pass

    try:
        import subprocess
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Get-Clipboard"],
            capture_output=True,
            text=True,
            creationflags=0x08000000 # CREATE_NO_WINDOW
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    except Exception:
        pass

    return ""

def set_clipboard_text(text: str) -> bool:
    """Writes text to Windows or fallback system clipboard."""
    try:
        import ctypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        _configure_win_clipboard(user32, kernel32)

        CF_UNICODETEXT = 13
        GMEM_MOVEABLE = 0x0002

        text_utf16 = text.encode("utf-16le") + b"\x00\x00"

        if user32.OpenClipboard(None):
            try:
                user32.EmptyClipboard()
                h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(text_utf16))
                if h_mem:
                    ptr = kernel32.GlobalLock(h_mem)
                    if ptr:
                        try:
                            ctypes.memmove(ptr, text_utf16, len(text_utf16))
                        finally:
                            kernel32.GlobalUnlock(h_mem)
                        if user32.SetClipboardData(CF_UNICODETEXT, h_mem):
                            return True
                    # Free allocation only if SetClipboardData did not take ownership
                    kernel32.GlobalFree(h_mem)
            finally:
                user32.CloseClipboard()
    except Exception:
        pass

    try:
        import subprocess
        p = subprocess.Popen(
            ["powershell", "-NoProfile", "-Command", "Set-Clipboard"],
            stdin=subprocess.PIPE,
            text=True,
            creationflags=0x08000000 # CREATE_NO_WINDOW
        )
        p.communicate(input=text)
        if p.returncode == 0:
            return True
    except Exception:
        pass

    return False

def load_keys_history() -> List[Dict[str, str]]:
    """Loads keys from local JSON file, validating structure."""
    if not os.path.exists(HISTORY_FILE):
        return []
    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            return []
        valid_entries: List[Dict[str, str]] = []
        for entry in data:
            if not isinstance(entry, dict):
                continue
            key = entry.get("key")
            provider = entry.get("provider", "Unknown")
            if isinstance(key, str) and key.strip():
                alias = entry.get("alias")
                if not isinstance(alias, str) or not alias:
                    alias = mask_key(str(provider), key)
                valid_entries.append({
                    "provider": str(provider),
                    "key": key,
                    "alias": alias,
                })
        return valid_entries
    except Exception:
        return []

def save_key_to_history(provider: str, key: str):
    """Saves a key to the history file if it does not already exist."""
    history = load_keys_history()
    
    # Check if duplicate
    for entry in history:
        if entry.get("key") == key:
            return
            
    # Mask key for alias
    alias = mask_key(provider, key)
    
    history.append({
        "provider": provider,
        "key": key,
        "alias": alias
    })
    
    try:
        with open(HISTORY_FILE, "w", encoding="utf-8") as f:
            json.dump(history, f, indent=2)
    except Exception:
        pass

def mask_key(provider: str, key: str) -> str:
    """Masks a key for safe UI display."""
    if key.startswith("mock-"):
        return f"{provider} (Mock Key)"
    if len(key) <= 10:
        return f"{provider} ({key}...)"
    return f"{provider} ({key[:8]}...{key[-4:]})"


def open_save_file_dialog(initial_path: str, file_format: str) -> Optional[Tuple[str, str]]:
    """Open a native OS Save As file dialog and return (selected_path, format) or None."""
    fmt = normalize_format(file_format)
    initial_dir = os.path.dirname(os.path.abspath(initial_path)) if initial_path else APP_DIR
    if not os.path.isdir(initial_dir):
        initial_dir = APP_DIR
    initial_name = os.path.basename(initial_path) if initial_path else f"wmd_results.{fmt}"
    if not initial_name:
        initial_name = f"wmd_results.{fmt}"

    filter_index_map = {"md": 1, "txt": 2, "pdf": 3}

    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            class OPENFILENAMEW(ctypes.Structure):
                _fields_ = [
                    ("lStructSize", wintypes.DWORD),
                    ("hwndOwner", wintypes.HWND),
                    ("hInstance", wintypes.HINSTANCE),
                    ("lpstrFilter", wintypes.LPCWSTR),
                    ("lpstrCustomFilter", wintypes.LPWSTR),
                    ("nMaxCustFilter", wintypes.DWORD),
                    ("nFilterIndex", wintypes.DWORD),
                    ("lpstrFile", ctypes.c_void_p),
                    ("nMaxFile", wintypes.DWORD),
                    ("lpstrFileTitle", wintypes.LPWSTR),
                    ("nMaxFileTitle", wintypes.DWORD),
                    ("lpstrInitialDir", wintypes.LPCWSTR),
                    ("lpstrTitle", wintypes.LPCWSTR),
                    ("Flags", wintypes.DWORD),
                    ("nFileOffset", wintypes.WORD),
                    ("nFileExtension", wintypes.WORD),
                    ("lpstrDefExt", wintypes.LPCWSTR),
                    ("lCustData", wintypes.LPARAM),
                    ("lpfnHook", ctypes.c_void_p),
                    ("lpTemplateName", wintypes.LPCWSTR),
                    ("pvReserved", ctypes.c_void_p),
                    ("dwReserved", wintypes.DWORD),
                    ("FlagsEx", wintypes.DWORD),
                ]

            OFN_OVERWRITEPROMPT = 0x00000002
            OFN_NOCHANGEDIR = 0x00000008
            OFN_PATHMUSTEXIST = 0x00000800

            file_buf = ctypes.create_unicode_buffer(initial_name, 4096)
            ofn = OPENFILENAMEW()
            ofn.lStructSize = ctypes.sizeof(OPENFILENAMEW)
            ofn.lpstrFilter = (
                "Markdown (*.md)\0*.md\0"
                "Plain Text (*.txt)\0*.txt\0"
                "PDF Document (*.pdf)\0*.pdf\0"
                "All Files (*.*)\0*.*\0\0"
            )
            ofn.nFilterIndex = filter_index_map.get(fmt, 1)
            ofn.lpstrFile = ctypes.addressof(file_buf)
            ofn.nMaxFile = len(file_buf)
            ofn.lpstrInitialDir = initial_dir
            ofn.lpstrTitle = "Save API Key Support Report"
            ofn.Flags = OFN_OVERWRITEPROMPT | OFN_PATHMUSTEXIST | OFN_NOCHANGEDIR
            ofn.lpstrDefExt = fmt

            comdlg32 = ctypes.windll.comdlg32
            comdlg32.GetSaveFileNameW.argtypes = [ctypes.POINTER(OPENFILENAMEW)]
            comdlg32.GetSaveFileNameW.restype = wintypes.BOOL

            if comdlg32.GetSaveFileNameW(ctypes.byref(ofn)):
                selected_path = file_buf.value.strip()
                if not selected_path:
                    return None
                ext = os.path.splitext(selected_path)[1].lower().lstrip(".")
                if ext in SUPPORTED_FORMATS:
                    chosen_fmt = ext
                else:
                    index_to_fmt = {1: "md", 2: "txt", 3: "pdf"}
                    chosen_fmt = index_to_fmt.get(ofn.nFilterIndex, fmt)
                return selected_path, chosen_fmt
            return None
        except Exception:
            pass

    # Fallback for non-Windows desktops
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        try:
            root.attributes("-topmost", True)
        except Exception:
            pass
        selected = filedialog.asksaveasfilename(
            title="Save API Key Support Report",
            initialdir=initial_dir,
            initialfile=initial_name,
            defaultextension=f".{fmt}",
            filetypes=[
                ("Markdown", "*.md"),
                ("Plain Text", "*.txt"),
                ("PDF Document", "*.pdf"),
                ("All Files", "*.*"),
            ],
        )
        root.destroy()
        if not selected:
            return None
        ext = os.path.splitext(selected)[1].lower().lstrip(".")
        chosen_fmt = ext if ext in SUPPORTED_FORMATS else fmt
        return selected, chosen_fmt
    except Exception:
        return None


class ExportReportModal(ModalScreen[Optional[Tuple[str, str]]]):
    """Modal dialog allowing the user to pick report format (md/txt/pdf) and save location."""

    BINDINGS = [
        Binding("escape", "cancel_export", "Cancel", show=False),
    ]

    CSS = """
    ExportReportModal {
        align: center middle;
        background: rgba(10, 14, 20, 0.78);
    }

    #export-modal-dialog {
        width: 76;
        max-width: 92%;
        height: auto;
        background: #161b22;
        border: round #58a6ff;
        padding: 1 2;
    }

    .export-field-label {
        color: #8b949e;
        text-style: bold;
        margin-top: 1;
        margin-bottom: 0;
    }

    #export-format-radios {
        background: #0d1117;
        border: solid #30363d;
        padding: 0 1;
        margin-top: 0;
        margin-bottom: 1;
        height: auto;
    }

    #export-path-row {
        height: auto;
        margin-top: 0;
        margin-bottom: 0;
    }

    #export-path-input {
        width: 4fr;
        margin-bottom: 0;
    }

    #btn-browse-export {
        width: 1fr;
        min-width: 12;
        margin-top: 0;
        margin-left: 1;
        height: 3;
    }

    #export-modal-error {
        color: #f85149;
        height: auto;
        margin-top: 1;
        margin-bottom: 0;
    }

    #export-modal-actions {
        height: auto;
        margin-top: 1;
    }

    #btn-confirm-export {
        width: 1fr;
        background: #238636;
        color: #ffffff;
        border: solid #2ea043;
        margin-top: 0;
        margin-right: 1;
    }
    #btn-confirm-export:hover {
        background: #2ea043;
    }

    #btn-cancel-export {
        width: 1fr;
        margin-top: 0;
    }
    """

    RADIO_ID_TO_FORMAT = {
        "radio-fmt-md": "md",
        "radio-fmt-txt": "txt",
        "radio-fmt-pdf": "pdf",
    }
    FORMAT_TO_RADIO_ID = {v: k for k, v in RADIO_ID_TO_FORMAT.items()}

    def __init__(self, default_path: str, default_format: str = "md") -> None:
        super().__init__()
        self._selected_format = normalize_format(default_format)
        self._default_path = swap_path_extension(default_path, self._selected_format)
        self._syncing_radio = False

    def compose(self) -> ComposeResult:
        with Vertical(id="export-modal-dialog"):
            yield Label("[ EXPORT VERIFICATION REPORT ]", classes="panel-title")
            yield Label("Select Output Format", classes="export-field-label")
            with RadioSet(id="export-format-radios"):
                yield RadioButton("Markdown (.md)", value=(self._selected_format == "md"), id="radio-fmt-md")
                yield RadioButton("Plain Text (.txt)", value=(self._selected_format == "txt"), id="radio-fmt-txt")
                yield RadioButton("PDF Document (.pdf)", value=(self._selected_format == "pdf"), id="radio-fmt-pdf")
            yield Label("Save File Location", classes="export-field-label")
            with Horizontal(id="export-path-row"):
                yield Input(
                    value=self._default_path,
                    placeholder="Enter destination file path...",
                    id="export-path-input",
                )
                yield Button("Browse...", id="btn-browse-export")
            yield Label("", id="export-modal-error")
            with Horizontal(id="export-modal-actions"):
                yield Button("Save Report", id="btn-confirm-export")
                yield Button("Cancel", id="btn-cancel-export")

    def on_mount(self) -> None:
        self.query_one("#export-format-radios", RadioSet).focus()

    def on_radio_set_changed(self, event: RadioSet.Changed) -> None:
        if self._syncing_radio or event.radio_set.id != "export-format-radios":
            return
        pressed_id = event.pressed.id or ""
        new_fmt = self.RADIO_ID_TO_FORMAT.get(pressed_id)
        if not new_fmt:
            return
        self._selected_format = new_fmt
        path_input = self.query_one("#export-path-input", Input)
        path_input.value = swap_path_extension(path_input.value, new_fmt)
        self.query_one("#export-modal-error", Label).update("")

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "export-path-input":
            self._confirm_save()

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "btn-cancel-export":
            self.action_cancel_export()
        elif event.button.id == "btn-confirm-export":
            self._confirm_save()
        elif event.button.id == "btn-browse-export":
            await self._browse_destination()

    async def _browse_destination(self) -> None:
        browse_btn = self.query_one("#btn-browse-export", Button)
        path_input = self.query_one("#export-path-input", Input)
        browse_btn.disabled = True
        try:
            selection = await asyncio.to_thread(
                open_save_file_dialog,
                path_input.value.strip() or self._default_path,
                self._selected_format,
            )
            if selection is None:
                return
            chosen_path, chosen_fmt = selection
            self._selected_format = chosen_fmt
            self._syncing_radio = True
            try:
                target_radio_id = self.FORMAT_TO_RADIO_ID.get(chosen_fmt)
                if target_radio_id:
                    self.query_one(f"#{target_radio_id}", RadioButton).value = True
            finally:
                self._syncing_radio = False
            path_input.value = chosen_path
            self.query_one("#export-modal-error", Label).update("")
        finally:
            browse_btn.disabled = False

    def _confirm_save(self) -> None:
        path_val = self.query_one("#export-path-input", Input).value.strip()
        if not path_val:
            self.query_one("#export-modal-error", Label).update("Please enter a destination file path.")
            self.query_one("#export-path-input", Input).focus()
            return
        self.dismiss((path_val, self._selected_format))

    def action_cancel_export(self) -> None:
        self.dismiss(None)


class ModelCheckApp(App):
    TITLE = f"=== WHAT MODEL DOES MY API KEY SUPPORT (v{APP_VERSION}) ==="
    show_command_palette = False
    CSS = """
    Screen {
        background: #0f141c;
        color: #e2e8f0;
    }

    Header {
        background: #1a2333;
        color: #58a6ff;
        text-align: center;
        height: 3;
        border-bottom: double #30363d;
        content-align: center middle;
        text-style: bold;
    }

    HeaderIcon {
        display: none;
    }

    Footer {
        background: #131924;
        color: #8b949e;
    }

    .main-grid {
        grid-size: 2;
        grid-columns: 1fr 2fr;
        padding: 1 1;
        grid-gutter: 1 2;
    }

    .control-panel {
        background: #161b22;
        border: round #30363d;
        padding: 1 2;
        height: 100%;
    }

    .display-panel {
        background: #161b22;
        border: round #30363d;
        padding: 0 2;
        height: 100%;
        overflow: hidden;
    }

    .panel-title {
        text-style: bold;
        color: #58a6ff;
        margin-bottom: 1;
        border-bottom: solid #30363d;
        padding-bottom: 1;
    }

    Label {
        color: #8b949e;
        margin-top: 1;
        text-style: bold;
    }

    Input {
        background: #0d1117;
        color: #c9d1d9;
        border: solid #30363d;
        margin-bottom: 1;
    }
    Input:focus {
        border: double #58a6ff;
    }

    Select {
        background: #0d1117;
        color: #c9d1d9;
        border: solid #30363d;
        margin-bottom: 1;
    }
    Select:focus {
        border: double #58a6ff;
    }

    Checkbox {
        margin-top: 1;
        margin-bottom: 1;
        color: #c9d1d9;
    }

    Button {
        background: #21262d;
        color: #58a6ff;
        border: solid #30363d;
        margin-top: 1;
        text-style: bold;
        width: 100%;
    }
    Button:hover {
        background: #30363d;
    }
    #btn-test {
        background: #238636;
        color: #ffffff;
        border: solid #2ea043;
    }
    #btn-test:hover {
        background: #2ea043;
    }

    #info-panel {
        height: auto;
        margin-bottom: 1;
        background: #161b22;
        border: none;
        padding: 0;
    }

    .info-row {
        height: 1;
        margin-bottom: 0;
    }

    .info-row Label {
        width: 1fr;
    }

    #progress-container {
        height: 1;
        margin-top: 0;
        margin-bottom: 0;
    }

    #progress-container Label {
        width: 35;
        text-style: bold;
    }

    #progress-bar {
        width: 1fr;
    }

    DataTable {
        background: #0d1117;
        border: solid #30363d;
        height: 100%;
        margin-top: 1;
    }

    .warning-text {
        color: #f0883e;
        text-style: bold;
    }

    .error-text {
        color: #f85149;
        text-style: bold;
    }

    .success-text {
        color: #56d364;
        text-style: bold;
    }

    .info-text {
        color: #79c0ff;
        text-style: bold;
    }

    #key-input-container {
        height: auto;
        margin-bottom: 1;
    }

    #key-input {
        width: 4fr;
        margin-bottom: 0;
    }

    #btn-clipboard-paste {
        width: 1fr;
        margin-top: 0;
        background: #21262d;
        color: #58a6ff;
        border: solid #30363d;
        height: 3;
        text-style: bold;
    }
    #btn-clipboard-paste:hover {
        background: #30363d;
    }

    #lbl-execution-status {
        text-style: bold;
        color: #8b949e;
        margin-bottom: 1;
    }

    #results-table {
        height: 1fr;
        margin-top: 0;
        margin-bottom: 0;
    }

    #details-viewer-container {
        height: 9;
        background: #0d1117;
        border: round #30363d;
        padding: 0 1;
        margin-bottom: 0;
    }

    #details-viewer-title {
        text-style: bold;
        color: #58a6ff;
        margin-bottom: 0;
        border-bottom: solid #30363d;
        padding-bottom: 0;
    }

    #details-viewer {
        color: #c9d1d9;
        overflow: auto scroll;
        height: 5;
    }

    #action-buttons-container {
        height: auto;
        margin-top: 1;
        margin-bottom: 0;
    }

    #btn-copy-active {
        width: 1fr;
        background: #21262d;
        color: #58a6ff;
        border: solid #30363d;
        height: 3;
        margin: 0 1 0 0;
        text-style: bold;
    }
    #btn-copy-active:hover {
        background: #30363d;
    }

    #btn-export-report {
        width: 1fr;
        background: #21262d;
        color: #58a6ff;
        border: solid #30363d;
        height: 3;
        margin: 0;
        text-style: bold;
    }
    #btn-export-report:hover {
        background: #30363d;
    }
    """

    BINDINGS = [
        Binding("ctrl+q", "quit", "Quit", show=True),
        Binding("ctrl+t", "test_key", "Test Key", show=True),
        Binding("ctrl+r", "reset", "Reset UI", show=True),
        Binding("ctrl+c", "copy_active", "Copy Active", show=True),
        Binding("ctrl+e", "export_report", "Export Report", show=True),
    ]

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.saved_keys: List[Dict[str, str]] = []
        self.testing_in_progress = False
        self.check_results: Dict[str, Any] = {}
        self.last_tested_provider: Optional[str] = None
        self._last_export_path: Optional[str] = None
        self._last_export_format: str = "md"

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        
        with Grid(classes="main-grid"):
            # Left Panel: Controls
            with Vertical(classes="control-panel"):
                yield Label("[ MAIN CONTROLS ]", classes="panel-title")
                
                yield Label("Saved Key History")
                self.history_select = Select(
                    options=[],
                    prompt="Select a saved key...",
                    id="history-select"
                )
                yield self.history_select
                
                yield Label("API Key")
                with Horizontal(id="key-input-container"):
                    self.key_input = Input(
                        placeholder="Paste your API key here (Press Enter to Test)",
                        id="key-input"
                    )
                    yield self.key_input
                    yield Button("Paste", id="btn-clipboard-paste")
                
                with Horizontal():
                    self.mask_toggle = Checkbox("Hide Key characters", value=False, id="mask-toggle")
                    yield self.mask_toggle
                    self.save_toggle = Checkbox("Save Key to History", value=True, id="save-toggle")
                    yield self.save_toggle
                
                yield Label("Provider Selection")
                self.provider_select = Select(
                    options=[
                        ("Auto-Detect", "Auto-Detect"),
                        ("Gemini", "Gemini"),
                        ("OpenAI", "OpenAI"),
                        ("Anthropic", "Anthropic"),
                        ("OpenRouter", "OpenRouter"),
                        ("Groq", "Groq"),
                        ("DeepSeek", "DeepSeek")
                    ],
                    value="Auto-Detect",
                    id="provider-select"
                )
                yield self.provider_select

                yield Button("Test API Key", id="btn-test")
                yield Button("Clear / Reset", id="btn-clear")
                
            # Right Panel: Display and Results
            with Vertical(classes="display-panel"):
                yield Label("[ DIAGNOSTICS & RESULTS ]", classes="panel-title")
                
                # Results Table
                self.results_table = DataTable(id="results-table")
                yield self.results_table

                # Progress Bar
                with Horizontal(id="progress-container"):
                    self.progress_label = Label("Testing progress: Idle")
                    yield self.progress_label
                    self.progress_bar = ProgressBar(total=100, show_eta=False, show_percentage=True, id="progress-bar")
                    yield self.progress_bar

                # Dynamic Info Panel
                with Vertical(id="info-panel"):
                    with Horizontal(classes="info-row"):
                        self.status_indicator = Label("STATUS: [bold #8b949e]IDLE[/bold #8b949e]", id="lbl-execution-status")
                        yield self.status_indicator
                        yield Label("Active Models: 0", id="lbl-active-models-count")
                    with Horizontal(classes="info-row"):
                        yield Label("Provider: Not Checked", id="lbl-detected-provider")
                        yield Label("Key Status: Waiting for input", id="lbl-key-status")
                
                # Details Panel
                with Vertical(id="details-viewer-container"):
                    yield Label("[ SELECTED MODEL ERROR/DETAILS ]", id="details-viewer-title")
                    self.details_viewer = Static("Highlight or select a model row above to view full details.", id="details-viewer")
                    yield self.details_viewer

                # Copy/Export Buttons
                with Horizontal(id="action-buttons-container"):
                    yield Button("Copy Active List", id="btn-copy-active")
                    yield Button("Export Report", id="btn-export-report")

        yield Footer()

    def on_mount(self) -> None:
        """Initialize UI elements after loading screen."""
        self.results_table.add_columns("Model Name", "Status", "Code", "Latency (ms)", "Details / API Error Messages")
        self.results_table.zebra_stripes = True
        self.results_table.cursor_type = "row"
        self.refresh_history()

    def refresh_history(self) -> None:
        """Loads keys from file and updates history select dropdown."""
        self.saved_keys = load_keys_history()
        options = [(entry["alias"], entry["key"]) for entry in self.saved_keys]
        self.history_select.set_options(options)

    def on_checkbox_changed(self, event: Checkbox.Changed) -> None:
        """Handles password masking toggle."""
        if event.checkbox.id == "mask-toggle":
            self.key_input.password = event.checkbox.value

    def on_select_changed(self, event: Select.Changed) -> None:
        """Handles selecting a key from history."""
        if event.select.id == "history-select" and isinstance(event.value, str):
            # Set the full key value into input
            self.key_input.value = event.value
            # Pre-detect the provider for the user
            detected, status_msg = detect_provider(event.value)
            if detected != "Unknown" and detected != "Unsupported":
                self.provider_select.value = detected
            else:
                self.provider_select.value = "Auto-Detect"

    def on_input_changed(self, event: Input.Changed) -> None:
        """Performs auto-detection on-the-fly as user types/pastes."""
        if event.input.id == "key-input" and not self.testing_in_progress:
            val = event.value.strip()
            if val:
                detected, status_msg = detect_provider(val)
                lbl_prov = self.query_one("#lbl-detected-provider", Label)
                lbl_status = self.query_one("#lbl-key-status", Label)
                
                if detected != "Unknown":
                    lbl_prov.update(f"Provider (Detected): [bold]{escape_markup(detected)}[/bold]")
                    lbl_status.update(f"Format Info: [cyan]{escape_markup(status_msg)}[/cyan]")
                    if detected in PROVIDER_MODELS:
                        self.provider_select.value = detected
                else:
                    lbl_prov.update("Provider: Unknown (Please select manually)")
                    lbl_status.update("[yellow]Cannot identify format automatically.[/yellow]")
            else:
                self.query_one("#lbl-detected-provider", Label).update("Provider: Not Checked")
                self.query_one("#lbl-key-status", Label).update("Key Status: Waiting for input")

    async def on_input_submitted(self, event: Input.Submitted) -> None:
        """Runs testing when Enter is pressed in Key Input."""
        if event.input.id == "key-input":
            await self.action_test_key()

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        """Handles buttons."""
        if event.button.id == "btn-test":
            await self.action_test_key()
        elif event.button.id == "btn-clear":
            self.action_reset()
        elif event.button.id == "btn-clipboard-paste":
            text = get_clipboard_text()
            if text:
                self.key_input.value = text.strip()
                self.notify("Key pasted from clipboard!", severity="info", timeout=2)
            else:
                self.notify("Clipboard is empty or inaccessible.", severity="warning", timeout=2)
        elif event.button.id == "btn-copy-active":
            self.action_copy_active()
        elif event.button.id == "btn-export-report":
            self.action_export_report()

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        """Dynamically displays details of the currently highlighted row."""
        self.update_details_from_row(event.row_key)

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        """Handles row selection/click."""
        self.update_details_from_row(event.row_key)

    def update_details_from_row(self, row_key) -> None:
        try:
            if hasattr(row_key, "value"):
                model_name = str(row_key.value)
            else:
                model_name = str(row_key)
                
            if model_name in self.check_results:
                res = self.check_results[model_name]
                status_text = res.status
                code_str = str(res.status_code) if res.status_code else "N/A"
                latency_str = f"{res.latency_ms:.1f} ms" if res.latency_ms > 0 else "N/A"
                error_msg = res.error_message or "No error details available."
                
                details_content = (
                    f"[bold cyan]Model:[/bold cyan] {escape_markup(res.model_name)}\n"
                    f"[bold cyan]Status:[/bold cyan] {escape_markup(status_text)} (Code: {escape_markup(code_str)})\n"
                    f"[bold cyan]Latency:[/bold cyan] {escape_markup(latency_str)}\n"
                    f"[bold cyan]Full API Message/Details:[/bold cyan]\n"
                    f"{escape_markup(error_msg)}"
                )
                self.details_viewer.update(details_content)
        except Exception as e:
            self.details_viewer.update(f"Error loading row details: {escape_markup(str(e))}")

    # --- Actions ---
    def action_copy_active(self) -> None:
        """Action handler to copy active models."""
        active_models = [m.model_name for m in self.check_results.values() if m.status == "Active"]
        if not active_models:
            self.notify("No active models to copy.", severity="warning", timeout=2)
            return
        
        bullet_list = "\n".join(f"- {name}" for name in active_models)
        clipboard_content = f"My API key supports the following active models:\n{bullet_list}"
        
        if set_clipboard_text(clipboard_content):
            self.notify(f"Copied {len(active_models)} active models to clipboard!", severity="info", timeout=2)
        else:
            self.notify("Failed to copy to clipboard.", severity="error", timeout=2)

    def action_export_report(self) -> None:
        """Open the export dialog to choose file location and format (md, txt, or pdf)."""
        if not self.check_results:
            self.notify("No results to export. Run a test first.", severity="warning", timeout=2)
            return

        default_path = self._last_export_path or REPORT_FILE
        self.push_screen(
            ExportReportModal(default_path=default_path, default_format=self._last_export_format),
            callback=self._on_export_modal_dismissed,
        )

    def _on_export_modal_dismissed(self, selection: Optional[Tuple[str, str]]) -> None:
        """Write the report in the chosen format and location after modal confirmation."""
        if selection is None:
            return

        file_path, file_format = selection
        provider_label = self.last_tested_provider or str(self.provider_select.value)
        default_dir = os.path.dirname(REPORT_FILE) or APP_DIR

        try:
            saved_path = export_report(
                self.check_results.values(),
                provider=provider_label,
                file_path=file_path,
                file_format=file_format,
                default_dir=default_dir,
            )
            self._last_export_path = saved_path
            self._last_export_format = normalize_format(file_format)
            self.notify(
                f"Report exported ({self._last_export_format.upper()}) to {saved_path}!",
                severity="info",
                timeout=4,
            )
        except Exception as e:
            self.notify(f"Export failed: {str(e)}", severity="error", timeout=4)

    def action_reset(self) -> None:
        """Resets the UI states."""
        if self.testing_in_progress:
            return
        self.key_input.value = ""
        self.provider_select.value = "Auto-Detect"
        self.history_select.clear()
        self.query_one("#lbl-detected-provider", Label).update("Provider: Not Checked")
        self.query_one("#lbl-key-status", Label).update("Key Status: Waiting for input")
        self.query_one("#lbl-active-models-count", Label).update("Active Models: 0")
        self.status_indicator.update("STATUS: [bold #8b949e]IDLE[/bold #8b949e]")
        self.progress_label.update("Testing progress: Idle")
        self.progress_bar.progress = 0
        self.results_table.clear()
        self.check_results = {}
        self.last_tested_provider = None
        self.details_viewer.update("Highlight or select a model row above to view full details.")

    async def action_test_key(self) -> None:
        """Validates and tests the API key against all models."""
        if self.testing_in_progress:
            return
            
        key_val = self.key_input.value.strip()
        if not key_val:
            self.query_one("#lbl-key-status", Label).update("[red]Error: API Key input is empty![/red]")
            return

        self.testing_in_progress = True
        self.results_table.clear()
        self.check_results = {}
        self.details_viewer.update("Testing models...")
        
        # Set status to TESTING
        self.status_indicator.update("STATUS: [bold #f0883e]TESTING...[/bold #f0883e]")
        
        try:
            # Determine provider
            provider = self.provider_select.value
            if provider == "Auto-Detect":
                detected, status_msg = detect_provider(key_val)
                if detected in ["Unknown", "Unsupported"]:
                    self.query_one("#lbl-key-status", Label).update("[red]Could not auto-detect provider. Please choose a provider manually.[/red]")
                    self.status_indicator.update("STATUS: [bold #56d364]COMPLETE[/bold #56d364]")
                    return
                provider = detected

            safe_provider = escape_markup(str(provider))
            self.last_tested_provider = str(provider)
            self.query_one("#lbl-detected-provider", Label).update(f"Testing Provider: [bold]{safe_provider}[/bold]")
            self.query_one("#lbl-key-status", Label).update("Pre-validating key...")

            checker = APIKeyChecker(str(provider), key_val)

            # 1. Early Validation Check
            is_valid, validation_msg = await checker.check_key_validity_early()
            if not is_valid:
                self.query_one("#lbl-key-status", Label).update(
                    f"[red]Failed Pre-validation: {escape_markup(validation_msg)}[/red]"
                )
                self.status_indicator.update("STATUS: [bold #56d364]COMPLETE[/bold #56d364]")
                return

            self.query_one("#lbl-key-status", Label).update("[green]Key Validated. Loading models...[/green]")

            # Save key to history if checked and valid
            if self.save_toggle.value and not key_val.startswith("mock-"):
                save_key_to_history(str(provider), key_val)
                self.refresh_history()

            # 2. Get Models to test (deduplicated so DataTable row keys never collide)
            models = list(dict.fromkeys(await checker.get_available_models()))
            if not models:
                self.query_one("#lbl-key-status", Label).update("[red]No models found to test for this provider.[/red]")
                self.status_indicator.update("STATUS: [bold #56d364]COMPLETE[/bold #56d364]")
                return

            self.progress_bar.total = len(models)
            self.progress_bar.progress = 0
            self.progress_label.update(f"Testing 0/{len(models)} models...")

            active_count = 0

            # 3. Test models concurrently in small batches (to prevent hitting limits just from checks)
            batch_size = 3
            sem = asyncio.Semaphore(batch_size)

            async def sem_check(mod, client):
                async with sem:
                    return await checker.check_single_model(mod, client)

            # We use a single httpx AsyncClient for connection reuse
            async with httpx.AsyncClient(timeout=12.0) as client:
                tasks = [sem_check(model, client) for model in models]

                # Run concurrently and update TUI as each finishes
                for future in asyncio.as_completed(tasks):
                    result = await future

                    # Store full result
                    self.check_results[result.model_name] = result

                    # Check status styling
                    status_style = "white"
                    if result.status == "Active":
                        status_style = "[green]Active[/green]"
                        active_count += 1
                    elif result.status == "Quota Exhausted":
                        status_style = "[orange3]Quota Exhausted[/orange3]"
                    elif "Restricted" in result.status:
                        status_style = "[yellow]Restricted (Free)[/yellow]"
                    elif "Unsupported" in result.status:
                        status_style = "[bright_black]Unsupported[/bright_black]"
                    else:
                        status_style = "[red]Error[/red]"

                    code_str = str(result.status_code) if result.status_code else "N/A"
                    latency_str = f"{result.latency_ms:.1f}" if result.latency_ms > 0 else "N/A"

                    # Truncate detail message for clean table layout
                    short_err = result.error_message or "Successfully responded"
                    if len(short_err) > 35:
                        short_err = short_err[:32] + "..."

                    # Add row to table (with specific key matching the model name)
                    self.results_table.add_row(
                        escape_markup(result.model_name),
                        status_style,
                        code_str,
                        latency_str,
                        escape_markup(short_err),
                        key=result.model_name
                    )

                    # Update progress bar
                    self.progress_bar.progress += 1
                    curr = int(self.progress_bar.progress)
                    self.progress_label.update(
                        f"Testing {curr}/{len(models)} models ({escape_markup(result.model_name)})..."
                    )
                    self.query_one("#lbl-active-models-count", Label).update(f"Active Models: {active_count}")

            self.progress_label.update(f"[green]Completed testing all {len(models)} models![/green]")
            self.query_one("#lbl-key-status", Label).update(f"[green]Verification Finished. {active_count} active models.[/green]")

            # Set status to COMPLETE
            self.status_indicator.update("STATUS: [bold #56d364]COMPLETE[/bold #56d364]")

            # Select first row by default to trigger details update
            if models:
                try:
                    self.results_table.move_cursor(row=0)
                    self.update_details_from_row(models[0])
                except Exception:
                    pass
        except Exception as exc:
            self.query_one("#lbl-key-status", Label).update(
                f"[red]Unexpected error: {escape_markup(str(exc))}[/red]"
            )
            self.status_indicator.update("STATUS: [bold #f85149]ERROR[/bold #f85149]")
        finally:
            self.testing_in_progress = False


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    """Parse command-line options for the application."""
    parser = argparse.ArgumentParser(
        prog=APP_NAME,
        description="Interactive TUI to check which LLM models your API key supports.",
    )
    parser.add_argument(
        "-V",
        "--version",
        action="store_true",
        help="Show application version and exit.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    """Application entrypoint."""
    args = parse_args(argv)
    if args.version:
        print(f"{APP_NAME} v{APP_VERSION}")
        return 0

    app = ModelCheckApp()
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
