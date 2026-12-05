import os
import time
import zlib
from typing import Any, Iterable, List, Optional, Sequence, Tuple

from version import APP_NAME, APP_VERSION

SUPPORTED_FORMATS: Tuple[str, ...] = ("md", "txt", "pdf")

FORMAT_LABELS = {
    "md": "Markdown (.md)",
    "txt": "Plain Text (.txt)",
    "pdf": "PDF Document (.pdf)",
}


def normalize_format(file_format: str) -> str:
    """Normalize and validate an export format string ('md', 'txt', or 'pdf')."""
    fmt = (file_format or "").strip().lower().lstrip(".")
    if fmt not in SUPPORTED_FORMATS:
        raise ValueError(
            f"Unsupported export format '{file_format}'. Expected one of: {', '.join(SUPPORTED_FORMATS)}."
        )
    return fmt


def swap_path_extension(path: str, file_format: str, default_stem: str = "wmd_results") -> str:
    """Update a path's extension to match the selected format when appropriate."""
    fmt = normalize_format(file_format)
    cleaned = (path or "").strip()
    if not cleaned:
        return f"{default_stem}.{fmt}"

    if cleaned.endswith(("/", "\\")) or os.path.isdir(cleaned):
        return os.path.join(cleaned, f"{default_stem}.{fmt}")

    root, ext = os.path.splitext(cleaned)
    if ext.lower() in (".md", ".txt", ".pdf"):
        return f"{root}.{fmt}"
    if not ext:
        return f"{cleaned}.{fmt}"
    return cleaned


def normalize_export_path(
    path: str,
    file_format: str,
    default_dir: Optional[str] = None,
    default_stem: str = "wmd_results",
) -> str:
    """Resolve user-entered export path to an absolute file path with matching extension."""
    fmt = normalize_format(file_format)
    cleaned = (path or "").strip()
    base_dir = default_dir or os.getcwd()

    if not cleaned:
        return os.path.abspath(os.path.join(base_dir, f"{default_stem}.{fmt}"))

    expanded = os.path.expanduser(cleaned)
    if not os.path.isabs(expanded):
        expanded = os.path.join(base_dir, expanded)

    if expanded.endswith(("/", "\\")) or os.path.isdir(expanded):
        expanded = os.path.join(expanded, f"{default_stem}.{fmt}")

    root, ext = os.path.splitext(expanded)
    if ext.lower() != f".{fmt}":
        if ext.lower() in (".md", ".txt", ".pdf"):
            expanded = f"{root}.{fmt}"
        else:
            expanded = f"{expanded}.{fmt}"

    return os.path.abspath(expanded)


def _format_code(status_code: Optional[int]) -> str:
    return str(status_code) if status_code else "N/A"


def _format_latency(latency_ms: float) -> str:
    return f"{latency_ms:.1f}ms" if latency_ms > 0 else "N/A"


def _clean_single_line(text: Optional[str], fallback: str = "Successfully responded") -> str:
    return " ".join((text or fallback).splitlines()).strip() or fallback


def format_markdown_report(
    results: Iterable[Any],
    provider: str,
    app_name: str = APP_NAME,
    app_version: str = APP_VERSION,
    tested_at: Optional[str] = None,
) -> str:
    """Build a Markdown verification report."""
    timestamp = tested_at or time.strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        "# API Key Support Report",
        "",
        f"- **App Version**: {app_name} v{app_version}",
        f"- **Provider**: {provider}",
        f"- **Tested At**: {timestamp}",
        "",
        "| Model Name | Status | Status Code | Latency | Details / API Error |",
        "|---|---|---|---|---|",
    ]
    for res in results:
        code_str = _format_code(res.status_code)
        latency_str = _format_latency(res.latency_ms)
        err_cleaned = _clean_single_line(res.error_message).replace("|", "\\|")
        lines.append(
            f"| {res.model_name} | {res.status} | {code_str} | {latency_str} | {err_cleaned} |"
        )
    return "\n".join(lines) + "\n"


def format_text_report(
    results: Sequence[Any],
    provider: str,
    app_name: str = APP_NAME,
    app_version: str = APP_VERSION,
    tested_at: Optional[str] = None,
) -> str:
    """Build an aligned plain-text verification report."""
    timestamp = tested_at or time.strftime("%Y-%m-%d %H:%M:%S")
    items = list(results)
    active_count = sum(1 for r in items if r.status == "Active")

    rows: List[Tuple[str, str, str, str, str]] = []
    for res in items:
        rows.append((
            str(res.model_name),
            str(res.status),
            _format_code(res.status_code),
            _format_latency(res.latency_ms),
            _clean_single_line(res.error_message),
        ))

    headers = ("Model Name", "Status", "Code", "Latency", "Details / API Error")
    w_model = max([len(headers[0])] + [len(r[0]) for r in rows])
    w_status = max([len(headers[1])] + [len(r[1]) for r in rows])
    w_code = max([len(headers[2])] + [len(r[2]) for r in rows])
    w_lat = max([len(headers[3])] + [len(r[3]) for r in rows])

    header_line = (
        f"{headers[0]:<{w_model}} | {headers[1]:<{w_status}} | "
        f"{headers[2]:<{w_code}} | {headers[3]:<{w_lat}} | {headers[4]}"
    )
    sep_line = (
        f"{'-' * w_model}-+-{'-' * w_status}-+-"
        f"{'-' * w_code}-+-{'-' * w_lat}-+-{'-' * 28}"
    )

    lines = [
        "API Key Support Report",
        "======================",
        f"App Version  : {app_name} v{app_version}",
        f"Provider     : {provider}",
        f"Tested At    : {timestamp}",
        f"Total Models : {len(items)} (Active: {active_count})",
        "",
        header_line,
        sep_line,
    ]
    for model, status, code, latency, details in rows:
        lines.append(
            f"{model:<{w_model}} | {status:<{w_status}} | {code:<{w_code}} | {latency:<{w_lat}} | {details}"
        )

    return "\n".join(lines) + "\n"


def _to_winansi_safe(text: str) -> str:
    """Convert text to characters representable in PDF WinAnsiEncoding."""
    replacements = {
        "\u2014": "--",
        "\u2013": "-",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2026": "...",
        "\u2022": "*",
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    return text.encode("cp1252", errors="replace").decode("cp1252")


def _pdf_escape(text: str) -> str:
    """Escape a string for use inside a PDF literal string `(...)`."""
    safe = _to_winansi_safe(text)
    return safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _estimate_text_width(text: str, font_size: float) -> float:
    """Approximate Helvetica string width in points for conservative cell wrapping."""
    width = 0.0
    for ch in text:
        if ch in "ilIj.,:;!'| ":
            width += 0.28
        elif ch in "MWmw@#%&":
            width += 0.82
        elif ch.isupper():
            width += 0.66
        else:
            width += 0.52
    return width * font_size


def _wrap_text_to_width(text: str, max_width_pt: float, font_size: float) -> List[str]:
    """Wrap text into lines that fit within `max_width_pt`."""
    cleaned = _clean_single_line(text, fallback="")
    if not cleaned:
        return [""]

    lines: List[str] = []
    current = ""
    for word in cleaned.split(" "):
        candidate = f"{current} {word}".strip() if current else word
        if _estimate_text_width(candidate, font_size) <= max_width_pt:
            current = candidate
            continue

        if current:
            lines.append(current)
            current = ""

        # Break oversized single tokens (such as long model identifiers or URLs)
        if _estimate_text_width(word, font_size) <= max_width_pt:
            current = word
        else:
            chunk = ""
            for ch in word:
                if chunk and _estimate_text_width(chunk + ch, font_size) > max_width_pt:
                    lines.append(chunk)
                    chunk = ch
                else:
                    chunk += ch
            current = chunk

    if current:
        lines.append(current)
    return lines or [""]


def _status_rgb(status: str) -> Tuple[float, float, float]:
    if status == "Active":
        return (0.09, 0.50, 0.22)
    if status == "Quota Exhausted":
        return (0.80, 0.39, 0.04)
    if "Restricted" in status:
        return (0.68, 0.49, 0.03)
    if "Unsupported" in status:
        return (0.42, 0.46, 0.51)
    return (0.76, 0.16, 0.16)


def _assemble_pdf(page_streams: List[bytes]) -> bytes:
    """Assemble raw PDF 1.4 bytes from per-page content streams."""
    objects: List[bytes] = []

    def add_obj(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    font_regular_id = add_obj(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    )
    font_bold_id = add_obj(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"
    )

    pages_placeholder_id = add_obj(b"")  # Replaced once page object IDs are known
    page_ids: List[int] = []

    for stream_bytes in page_streams:
        compressed = zlib.compress(stream_bytes)
        content_id = add_obj(
            f"<< /Length {len(compressed)} /Filter /FlateDecode >>\nstream\n".encode("ascii")
            + compressed
            + b"\nendstream"
        )
        page_id = add_obj(
            (
                f"<< /Type /Page /Parent {pages_placeholder_id} 0 R "
                f"/MediaBox [0 0 842 595] "
                f"/Resources << /Font << /F1 {font_regular_id} 0 R /F2 {font_bold_id} 0 R >> >> "
                f"/Contents {content_id} 0 R >>"
            ).encode("ascii")
        )
        page_ids.append(page_id)

    kids_str = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[pages_placeholder_id - 1] = (
        f"<< /Type /Pages /Kids [{kids_str}] /Count {len(page_ids)} >>".encode("ascii")
    )
    catalog_id = add_obj(f"<< /Type /Catalog /Pages {pages_placeholder_id} 0 R >>".encode("ascii"))

    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: List[int] = [0]
    for idx, obj_body in enumerate(objects, start=1):
        offsets.append(len(output))
        output.extend(f"{idx} 0 obj\n".encode("ascii"))
        output.extend(obj_body)
        output.extend(b"\nendobj\n")

    xref_offset = len(output)
    output.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    output.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        output.extend(f"{off:010d} 00000 n \n".encode("ascii"))

    output.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(output)


def build_pdf_report(
    results: Sequence[Any],
    provider: str,
    app_name: str = APP_NAME,
    app_version: str = APP_VERSION,
    tested_at: Optional[str] = None,
) -> bytes:
    """Build a multi-page A4 landscape PDF verification report without external dependencies."""
    timestamp = tested_at or time.strftime("%Y-%m-%d %H:%M:%S")
    items = list(results)

    page_w, page_h = 842.0, 595.0
    margin_x = 36.0
    bottom_limit = 44.0
    usable_w = page_w - (2 * margin_x)

    # Column definitions: (title, width)
    columns = [
        ("Model Name", 200.0),
        ("Status", 125.0),
        ("Code", 50.0),
        ("Latency", 65.0),
        ("Details / API Error", usable_w - 440.0),
    ]
    col_x: List[float] = []
    cur_x = margin_x
    for _, col_w in columns:
        col_x.append(cur_x)
        cur_x += col_w

    active_count = sum(1 for r in items if r.status == "Active")
    restricted_count = sum(1 for r in items if "Restricted" in r.status)
    quota_count = sum(1 for r in items if r.status == "Quota Exhausted")
    unsupported_count = sum(1 for r in items if "Unsupported" in r.status)
    error_count = len(items) - active_count - restricted_count - quota_count - unsupported_count
    summary_line = (
        f"Total: {len(items)}   |   Active: {active_count}   |   Restricted: {restricted_count}   |   "
        f"Quota Exhausted: {quota_count}   |   Unsupported: {unsupported_count}   |   Errors: {error_count}"
    )

    body_font_size = 8.5
    line_height = 11.0
    cell_pad_x = 6.0
    cell_pad_y = 5.0
    header_row_h = 22.0

    # Pre-wrap all rows so pagination is deterministic
    prepared_rows: List[Tuple[List[List[str]], float, Tuple[float, float, float]]] = []
    for res in items:
        cell_values = [
            str(res.model_name),
            str(res.status),
            _format_code(res.status_code),
            _format_latency(res.latency_ms),
            _clean_single_line(res.error_message),
        ]
        wrapped_cells = [
            _wrap_text_to_width(val, columns[i][1] - 2 * cell_pad_x, body_font_size)
            for i, val in enumerate(cell_values)
        ]
        max_lines = max(len(lines) for lines in wrapped_cells)
        row_h = max(18.0, (max_lines * line_height) + (2 * cell_pad_y))
        prepared_rows.append((wrapped_cells, row_h, _status_rgb(str(res.status))))

    pages_ops: List[List[str]] = []

    def draw_text(ops: List[str], font: str, size: float, x: float, y: float, rgb: Tuple[float, float, float], text: str) -> None:
        r, g, b = rgb
        ops.append(
            f"BT /{font} {size:.1f} Tf {r:.3f} {g:.3f} {b:.3f} rg 1 0 0 1 {x:.2f} {y:.2f} Tm ({_pdf_escape(text)}) Tj ET"
        )

    def draw_rect(ops: List[str], x: float, y: float, w: float, h: float, fill_rgb: Tuple[float, float, float]) -> None:
        r, g, b = fill_rgb
        ops.append(f"{r:.3f} {g:.3f} {b:.3f} rg {x:.2f} {y:.2f} {w:.2f} {h:.2f} re f")

    def draw_hline(ops: List[str], x1: float, x2: float, y: float, rgb: Tuple[float, float, float], width: float = 0.5) -> None:
        r, g, b = rgb
        ops.append(f"{width:.2f} w {r:.3f} {g:.3f} {b:.3f} RG {x1:.2f} {y:.2f} m {x2:.2f} {y:.2f} l S")

    def draw_table_header(ops: List[str], top_y: float) -> float:
        rect_y = top_y - header_row_h
        draw_rect(ops, margin_x, rect_y, usable_w, header_row_h, (0.129, 0.149, 0.176))
        for idx, (title, _) in enumerate(columns):
            draw_text(ops, "F2", 9.0, col_x[idx] + cell_pad_x, rect_y + 7.0, (1.0, 1.0, 1.0), title)
        return rect_y

    def start_page(is_first: bool) -> Tuple[List[str], float]:
        ops: List[str] = []
        if is_first:
            banner_h = 52.0
            banner_y = page_h - 36.0 - banner_h
            draw_rect(ops, margin_x, banner_y, usable_w, banner_h, (0.102, 0.137, 0.200))
            draw_text(ops, "F2", 15.0, margin_x + 14.0, banner_y + 29.0, (1.0, 1.0, 1.0), "API Key Support Report")
            draw_text(
                ops,
                "F1",
                9.5,
                margin_x + 14.0,
                banner_y + 12.0,
                (0.79, 0.84, 0.90),
                f"{app_name} v{app_version}   |   Provider: {provider}   |   Tested At: {timestamp}",
            )
            summary_y = banner_y - 16.0
            draw_text(ops, "F2", 9.0, margin_x + 2.0, summary_y, (0.18, 0.23, 0.30), summary_line)
            table_top_y = summary_y - 10.0
        else:
            draw_text(
                ops,
                "F2",
                10.0,
                margin_x,
                page_h - 34.0,
                (0.18, 0.23, 0.30),
                f"API Key Support Report ({provider}) - Continued",
            )
            table_top_y = page_h - 46.0

        cursor_y = draw_table_header(ops, table_top_y)
        return ops, cursor_y

    current_ops, cursor_y = start_page(is_first=True)
    for row_idx, (wrapped_cells, row_h, status_color) in enumerate(prepared_rows):
        if cursor_y - row_h < bottom_limit:
            pages_ops.append(current_ops)
            current_ops, cursor_y = start_page(is_first=False)

        row_bottom = cursor_y - row_h
        if row_idx % 2 == 1:
            draw_rect(current_ops, margin_x, row_bottom, usable_w, row_h, (0.965, 0.973, 0.980))

        for col_idx, cell_lines in enumerate(wrapped_cells):
            font = "F2" if col_idx == 1 else "F1"
            color = status_color if col_idx == 1 else (0.12, 0.14, 0.18)
            for line_idx, line_text in enumerate(cell_lines):
                text_y = cursor_y - cell_pad_y - body_font_size - (line_idx * line_height)
                draw_text(current_ops, font, body_font_size, col_x[col_idx] + cell_pad_x, text_y, color, line_text)

        draw_hline(current_ops, margin_x, margin_x + usable_w, row_bottom, (0.84, 0.87, 0.90), 0.5)
        cursor_y = row_bottom

    pages_ops.append(current_ops)

    # Add footer with page numbers to every page
    total_pages = len(pages_ops)
    for page_num, ops in enumerate(pages_ops, start=1):
        draw_hline(ops, margin_x, margin_x + usable_w, 32.0, (0.84, 0.87, 0.90), 0.5)
        draw_text(ops, "F1", 8.0, margin_x, 20.0, (0.40, 0.45, 0.52), f"Generated by {app_name} v{app_version}")
        draw_text(
            ops,
            "F1",
            8.0,
            page_w - margin_x - 55.0,
            20.0,
            (0.40, 0.45, 0.52),
            f"Page {page_num} of {total_pages}",
        )

    page_streams = ["\n".join(ops).encode("cp1252", errors="replace") for ops in pages_ops]
    return _assemble_pdf(page_streams)


def export_report(
    results: Iterable[Any],
    provider: str,
    file_path: str,
    file_format: str,
    app_name: str = APP_NAME,
    app_version: str = APP_VERSION,
    tested_at: Optional[str] = None,
    default_dir: Optional[str] = None,
) -> str:
    """Write a verification report in md, txt, or pdf format and return the saved path."""
    fmt = normalize_format(file_format)
    items = list(results)
    target_path = normalize_export_path(file_path, fmt, default_dir=default_dir)

    parent_dir = os.path.dirname(target_path)
    if parent_dir:
        os.makedirs(parent_dir, exist_ok=True)

    if fmt == "md":
        content = format_markdown_report(
            items, provider=provider, app_name=app_name, app_version=app_version, tested_at=tested_at
        )
        with open(target_path, "w", encoding="utf-8") as f:
            f.write(content)
    elif fmt == "txt":
        content = format_text_report(
            items, provider=provider, app_name=app_name, app_version=app_version, tested_at=tested_at
        )
        with open(target_path, "w", encoding="utf-8") as f:
            f.write(content)
    else:
        pdf_bytes = build_pdf_report(
            items, provider=provider, app_name=app_name, app_version=app_version, tested_at=tested_at
        )
        with open(target_path, "wb") as f:
            f.write(pdf_bytes)

    return target_path
