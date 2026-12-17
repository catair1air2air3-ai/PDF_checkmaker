#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Интерактивный генератор PDF-чеков из CSV/JSON и HTML-шаблонов."""

import csv
import html
import json
import os
import platform
import re
import subprocess
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

try:
    from weasyprint import HTML
    from weasyprint.text.fonts import FontConfiguration
except (ImportError, OSError) as exc:
    print("WeasyPrint не может загрузить системные библиотеки (Pango/Cairo).")
    print("  Причина: " + str(exc))
    print("  Windows: установите MSYS2 и выполните в UCRT64 shell:")
    print("    pacman -S mingw-w64-ucrt-x86_64-pango")
    print("    set WEASYPRINT_DLL_DIRECTORIES=C:\\msys64\\ucrt64\\bin")
    print("  macOS:   brew install pango")
    print("  Либо:    pip install -r requirements.txt")
    sys.exit(1)

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
TEMPLATES_DIR = ROOT / "templates"
OUTPUT_DIR = ROOT / "output"
FONTS_DIR = ROOT / "fonts"

PLACEHOLDER = re.compile(r"{{\s*([A-Za-z0-9_.\-]+)\s*}}")
INVOICE_KEYS = ("invoice_id", "invoiceId", "invoice", "id", "number", "номер", "№")
FONT_FILES = ("DejaVuSans.ttf", "Roboto-Regular.ttf", "Roboto.ttf")
DATA_SUFFIXES = (".csv", ".json")


def line(char="="):
    print(char * 60)


def header(title):
    print()
    line()
    print("  " + title)
    line()


def rel(path):
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def numbered(items, title):
    header(title)
    for number, item in enumerate(items, 1):
        print(f"  {number:>2}. {item}")
    print()


def choose(prompt, count):
    while True:
        raw = input(prompt).strip()
        if not raw:
            return 0
        if raw.isdigit() and 1 <= int(raw) <= count:
            return int(raw) - 1
        print(f"  Некорректный ввод. Введите число от 1 до {count}.")


def choose_invoice(prompt, records):
    ids = [record["invoice_id"] for record in records]
    while True:
        raw = input(prompt).strip()
        if not raw:
            return 0
        if raw in ids:
            return ids.index(raw)
        if raw.isdigit() and 1 <= int(raw) <= len(records):
            return int(raw) - 1
        print(f"  Некорректный ввод. Введите номер 1..{len(records)} или точный invoice id.")


def load_records(path):
    suffix = path.suffix.lower()

    if suffix == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as handle:
            sample = handle.read(4096)
            handle.seek(0)
            try:
                delimiter = csv.Sniffer().sniff(sample, delimiters=";,\t|").delimiter
            except csv.Error:
                delimiter = ";"
            reader = csv.DictReader(handle, delimiter=delimiter)
            return [
                {str(k).strip(): ("" if v is None else str(v).strip())
                 for k, v in row.items() if k is not None}
                for row in reader
            ]

    if suffix == ".json":
        with path.open(encoding="utf-8-sig") as handle:
            payload = json.load(handle)
        if isinstance(payload, list):
            raw_records = payload
        elif isinstance(payload, dict):
            raw_records = None
            for key in ("invoices", "checks", "items", "records", "data"):
                if isinstance(payload.get(key), list):
                    raw_records = payload[key]
                    break
            if raw_records is None:
                raw_records = [payload]
        else:
            raw_records = []
        result = []
        for record in raw_records:
            if not isinstance(record, dict):
                continue
            result.append({str(k): ("" if v is None else str(v)) for k, v in record.items()})
        return result

    return []


def parse_number(value):
    if value is None:
        return None
    text = str(value).strip().replace("\xa0", " ").replace(" ", "")
    if not text:
        return None
    text = text.replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return None


def format_number(value):
    if value is None:
        return ""
    if abs(value - round(value)) < 1e-9:
        return str(int(round(value)))
    return f"{value:.2f}".replace(".", ",")


def enrich_record(record):
    row = dict(record)
    computed_total = 0.0
    has_line = False

    for index in range(1, 20):
        qty_key = f"qty{index}"
        price_key = f"unit_price{index}"
        line_key = f"line_total{index}"
        if qty_key not in row and price_key not in row and f"item{index}" not in row:
            continue
        qty = parse_number(row.get(qty_key))
        price = parse_number(row.get(price_key))
        line = parse_number(row.get(line_key))
        if line is None and qty is not None and price is not None:
            line = qty * price
            row[line_key] = format_number(line)
        if line is not None:
            computed_total += line
            has_line = True

    if not str(row.get("total", "")).strip() and has_line:
        row["total"] = format_number(computed_total)
    return row


def ensure_invoice_ids(records):
    normalized = []
    for index, record in enumerate(records, 1):
        row = enrich_record(record)
        invoice_id = ""
        for key in INVOICE_KEYS:
            if row.get(key):
                invoice_id = str(row[key]).strip()
                break
        if not invoice_id:
            invoice_id = "INV-" + f"{index:03d}"
        row["invoice_id"] = invoice_id
        normalized.append(row)
    return normalized


def find_font():
    candidates = [FONTS_DIR / name for name in FONT_FILES]
    system = platform.system()
    if system == "Windows":
        windir = Path(os.environ.get("WINDIR", r"C:\Windows"))
        candidates += [windir / "Fonts" / name for name in FONT_FILES]
    elif system == "Darwin":
        for folder in ("/System/Library/Fonts/Supplemental", "/Library/Fonts", "/System/Library/Fonts"):
            candidates += [Path(folder) / name for name in FONT_FILES]
    else:
        candidates += [Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")]
    try:
        import matplotlib
        candidates.append(Path(matplotlib.get_data_path()) / "fonts" / "ttf" / "DejaVuSans.ttf")
    except Exception:
        pass
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def font_css():
    fallback = '<style>body, table, th, td { font-family: "DejaVu Sans", "Roboto", Arial, sans-serif; }</style>'
    font = find_font()
    if font is None:
        print("  Внимание: шрифт DejaVu Sans/Roboto не найден, используется системный.")
        return fallback
    uri = font.as_uri()
    css_lines = [
        "<style>",
        '@font-face { font-family: "CheckFont"; src: url("' + uri + '") format("truetype"); }',
        'body, table, th, td { font-family: "CheckFont", "DejaVu Sans", "Roboto", Arial, sans-serif !important; }',
        "</style>",
    ]
    return "\n".join(css_lines)


def render(template_text, record):
    def replace(match):
        return html.escape(str(record.get(match.group(1), "")))

    filled = PLACEHOLDER.sub(replace, template_text)
    css = font_css()
    if "</head>" in filled:
        return filled.replace("</head>", css + "\n</head>", 1)
    return css + "\n" + filled


def safe_name(value):
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(value)).strip(" .")
    return cleaned or "check"


def open_pdf(path):
    system = platform.system()
    try:
        if system == "Windows":
            os.startfile(str(path))
        elif system == "Darwin":
            subprocess.run(["open", str(path)], check=False)
        else:
            subprocess.run(["xdg-open", str(path)], check=False)
        print("  PDF открыт в системной программе.")
    except Exception as exc:
        print("  Не удалось открыть PDF автоматически: " + str(exc))
        print("  Откройте файл вручную: " + str(path))


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    data_files = sorted(
        p for p in DATA_DIR.rglob("*")
        if p.is_file() and p.suffix.lower() in DATA_SUFFIXES
    ) if DATA_DIR.is_dir() else []
    templates = sorted(
        p for p in TEMPLATES_DIR.rglob("*.html")
    ) if TEMPLATES_DIR.is_dir() else []

    header("PDF_checkmaker — генератор чеков")
    print("  Рабочая директория: " + str(ROOT))

    if not data_files:
        print("\n  Нет CSV/JSON файлов в " + rel(DATA_DIR))
        return
    if not templates:
        print("\n  Нет HTML-шаблонов в " + rel(TEMPLATES_DIR))
        return

    numbered(data_files, "Доступные файлы с данными")
    numbered(templates, "Доступные HTML-шаблоны")

    data_path = data_files[choose("Номер файла с данными [1]: ", len(data_files))]
    template_path = templates[choose("Номер шаблона [1]: ", len(templates))]

    records = ensure_invoice_ids(load_records(data_path))
    if not records:
        print("\n  В выбранном файле нет подходящих записей.")
        return

    print("\n  Файл данных: " + rel(data_path))
    print("  Шаблон:      " + rel(template_path))
    labels = []
    for record in records:
        parts = [record.get("invoice_id", ""), record.get("date", ""), record.get("company", "")]
        total = str(record.get("total", "")).strip()
        if total:
            parts.append("итого: " + total)
        labels.append("  |  ".join(part for part in parts if part))
    numbered(labels, "Доступные чеки (invoice id)")

    record = records[choose_invoice("Номер или invoice_id чека [1]: ", records)]
    print("\n  Выбран чек: " + record["invoice_id"])

    output_path = OUTPUT_DIR / (safe_name(template_path.stem) + "_" + safe_name(record["invoice_id"]) + ".pdf")
    template_text = template_path.read_text(encoding="utf-8")
    document = HTML(string=render(template_text, record), base_url=str(template_path.parent))
    document.write_pdf(str(output_path), font_config=FontConfiguration())

    print("  PDF сохранён: " + rel(output_path))
    open_pdf(output_path)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\n  Отменено пользователем.")
