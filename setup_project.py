#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Генератор структуры проекта PDF_checkmaker."""

import sys
import textwrap
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PROJECT_ROOT = Path(__file__).resolve().parent

DIRECTORIES = [
    PROJECT_ROOT / "templates",
    PROJECT_ROOT / "data" / "akt",
    PROJECT_ROOT / "data" / "ttn",
    PROJECT_ROOT / "data" / "nakladnaya",
    PROJECT_ROOT / "output",
    PROJECT_ROOT / "fonts",
]


def create_structure():
    """Создаёт все необходимые папки проекта."""
    for directory in DIRECTORIES:
        directory.mkdir(parents=True, exist_ok=True)
        print(f"  [папка] {directory.relative_to(PROJECT_ROOT)}")


def write_file(path, content):
    """Записывает файл в UTF-8, создавая при необходимости родительскую папку."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = textwrap.dedent(content).lstrip("\n")
    path.write_text(text, encoding="utf-8", newline="\n")
    print(f"  [файл]  {path.relative_to(PROJECT_ROOT)}")


GENERATE_PDFS_PY = r'''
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
'''

REQUIREMENTS = r'''
weasyprint>=60.0
'''

README_MD = r'''
# PDF_checkmaker

Интерактивный генератор PDF-чеков из CSV/JSON-файлов и HTML-шаблонов.

## Установка

```bash
pip install -r requirements.txt
```

### Windows

WeasyPrint использует Pango. Если при запуске ошибка `cannot load library 'libgobject-2.0-0'`:

1. Установите [MSYS2](https://www.msys2.org/) с настройками по умолчанию.
2. В окне **MSYS2 UCRT64** выполните:
   ```bash
   pacman -S mingw-w64-ucrt-x86_64-pango
   ```
3. В `cmd.exe` перед запуском скрипта укажите путь к DLL:
   ```cmd
   set WEASYPRINT_DLL_DIRECTORIES=C:\msys64\ucrt64\bin
   python generate_pdfs.py
   ```
   Либо в PowerShell: `$env:WEASYPRINT_DLL_DIRECTORIES='C:\msys64\ucrt64\bin'`.

### macOS / Linux

```bash
brew install pango          # macOS (или: brew install weasyprint)
python3 -m pip install -r requirements.txt
```

На Linux Pango обычно уже установлен.

## Шрифт

Для кириллицы положите `DejaVuSans.ttf` или `Roboto-Regular.ttf` в папку `fonts/` проекта. Скрипт также ищет шрифт в системных директориях Windows/macOS/Linux и (если установлен) в `matplotlib`. Если шрифт не найден, используется системный fallback.

## Запуск

```bash
python generate_pdfs.py
```

Скрипт:

1. Находит все `.csv` и `.json` файлы в `data/` (включая вложенные папки).
2. Находит все `.html` шаблоны в `templates/`.
3. Выводит оба списка с нумерацией и предлагает выбрать файл данных и шаблон.
4. Показывает список чеков по `invoice_id` и предлагает выбрать один (номером или точным id).
5. Подставляет данные в шаблон, сохраняет PDF в `output/` и открывает его системной программой.

## Формат данных

CSV — разделитель `;` или `,` (определяется автоматически), кодировка UTF-8. Пример подробного чека (3 товара, количество, цена за единицу, итого):

```
invoice_id;date;company;item1;qty1;unit_price1;item2;qty2;unit_price2;item3;qty3;unit_price3;total
INV-001;17.12.2026;ООО "Ромашка";Бумага А4;2;350,00;Ручка шариковая;10;25,00;Папка-скоросшиватель;5;60,00;1250,00
```

Готовый пример: `data/checks_detailed.csv` (5 строк).

JSON — список объектов или объект со списком в ключе `invoices`, `checks`, `items`, `records` или `data`:

```json
[
  {"invoice_id": "INV-001", "date": "17.12.2026", "company": "ООО Ромашка", "item1": "Бумага А4", "qty1": 2, "unit_price1": "350,00", "total": "700,00"}
]
```

Если поле `invoice_id` отсутствует, скрипт попробует `id`, `number`, `invoice` и т.п., а иначе присвоит `INV-001`, `INV-002`, ... Если `total` не указан, он считается автоматически из пар `qtyN` × `unit_priceN`.

## Шаблоны

Плейсхолдеры записываются как `{{ invoice_id }}`, `{{ date }}`, `{{ company }}`, `{{ amount }}`, `{{ description }}` — любые ключи из выбранной строки данных. Значения экранируются HTML.
'''

TEMPLATE_AKT = r'''
<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <title>Чек — Акт</title>
  <style>
    body { font-family: "DejaVu Sans", "Roboto", Arial, sans-serif; font-size: 11pt; color: #111; margin: 24px; }
    .head { text-align: center; margin-bottom: 14px; }
    h1 { font-size: 18pt; margin: 0 0 6px 0; }
    .meta { margin: 4px 0; }
    table { width: 100%; border-collapse: collapse; margin-top: 14px; }
    th, td { border: 1px solid #333; padding: 6px 8px; text-align: left; vertical-align: top; }
    th { background: #f2f2f2; }
    .num { text-align: right; white-space: nowrap; }
    .total-row td { font-weight: bold; background: #fafafa; }
    .footer { margin-top: 18px; font-size: 9pt; color: #444; }
  </style>
</head>
<body>
  <div class="head">
    <h1>ЧЕК / АКТ</h1>
    <div class="meta">Документ № {{ invoice_id }} от {{ date }}</div>
    <div class="meta">Контрагент: <strong>{{ company }}</strong></div>
  </div>

  <table>
    <thead>
      <tr>
        <th style="width: 5%;">№</th>
        <th>Наименование товара / услуги</th>
        <th style="width: 14%;">Кол-во</th>
        <th style="width: 18%;">Цена за ед.</th>
        <th style="width: 18%;">Сумма</th>
      </tr>
    </thead>
    <tbody>
      <tr>
        <td class="num">1</td>
        <td>{{ item1 }}</td>
        <td class="num">{{ qty1 }}</td>
        <td class="num">{{ unit_price1 }}</td>
        <td class="num">{{ line_total1 }}</td>
      </tr>
      <tr>
        <td class="num">2</td>
        <td>{{ item2 }}</td>
        <td class="num">{{ qty2 }}</td>
        <td class="num">{{ unit_price2 }}</td>
        <td class="num">{{ line_total2 }}</td>
      </tr>
      <tr>
        <td class="num">3</td>
        <td>{{ item3 }}</td>
        <td class="num">{{ qty3 }}</td>
        <td class="num">{{ unit_price3 }}</td>
        <td class="num">{{ line_total3 }}</td>
      </tr>
      <tr class="total-row">
        <td colspan="4" class="num">Итого за всю покупку:</td>
        <td class="num">{{ total }}</td>
      </tr>
    </tbody>
  </table>

  <div class="footer">Сформировано автоматически. Документ № {{ invoice_id }}.</div>
</body>
</html>
'''

TEMPLATE_TTN = r'''
<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <title>Чек — ТТН</title>
  <style>
    body { font-family: "DejaVu Sans", "Roboto", Arial, sans-serif; font-size: 11pt; color: #111; margin: 24px; }
    .head { text-align: center; margin-bottom: 14px; }
    h1 { font-size: 18pt; margin: 0 0 6px 0; }
    .meta { margin: 4px 0; }
    table { width: 100%; border-collapse: collapse; margin-top: 14px; }
    th, td { border: 1px solid #333; padding: 6px 8px; text-align: left; vertical-align: top; }
    th { background: #f2f2f2; }
    .num { text-align: right; white-space: nowrap; }
    .total-row td { font-weight: bold; background: #fafafa; }
    .footer { margin-top: 18px; font-size: 9pt; color: #444; }
  </style>
</head>
<body>
  <div class="head">
    <h1>ЧЕК / ТТН</h1>
    <div class="meta">Товарная накладная № {{ invoice_id }} от {{ date }}</div>
    <div class="meta">Контрагент: <strong>{{ company }}</strong></div>
  </div>

  <table>
    <thead>
      <tr>
        <th style="width: 5%;">№</th>
        <th>Наименование товара</th>
        <th style="width: 14%;">Кол-во</th>
        <th style="width: 18%;">Цена за ед.</th>
        <th style="width: 18%;">Сумма</th>
      </tr>
    </thead>
    <tbody>
      <tr>
        <td class="num">1</td>
        <td>{{ item1 }}</td>
        <td class="num">{{ qty1 }}</td>
        <td class="num">{{ unit_price1 }}</td>
        <td class="num">{{ line_total1 }}</td>
      </tr>
      <tr>
        <td class="num">2</td>
        <td>{{ item2 }}</td>
        <td class="num">{{ qty2 }}</td>
        <td class="num">{{ unit_price2 }}</td>
        <td class="num">{{ line_total2 }}</td>
      </tr>
      <tr>
        <td class="num">3</td>
        <td>{{ item3 }}</td>
        <td class="num">{{ qty3 }}</td>
        <td class="num">{{ unit_price3 }}</td>
        <td class="num">{{ line_total3 }}</td>
      </tr>
      <tr class="total-row">
        <td colspan="4" class="num">Итого за всю покупку:</td>
        <td class="num">{{ total }}</td>
      </tr>
    </tbody>
  </table>

  <div class="footer">Сформировано автоматически. Документ № {{ invoice_id }}.</div>
</body>
</html>
'''

TEMPLATE_NAKLADNAYA = r'''
<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <title>Чек — Накладная</title>
  <style>
    body { font-family: "DejaVu Sans", "Roboto", Arial, sans-serif; font-size: 11pt; color: #111; margin: 24px; }
    .head { text-align: center; margin-bottom: 14px; }
    h1 { font-size: 18pt; margin: 0 0 6px 0; }
    .meta { margin: 4px 0; }
    table { width: 100%; border-collapse: collapse; margin-top: 14px; }
    th, td { border: 1px solid #333; padding: 6px 8px; text-align: left; vertical-align: top; }
    th { background: #f2f2f2; }
    .num { text-align: right; white-space: nowrap; }
    .total-row td { font-weight: bold; background: #fafafa; }
    .footer { margin-top: 18px; font-size: 9pt; color: #444; }
  </style>
</head>
<body>
  <div class="head">
    <h1>ЧЕК / НАКЛАДНАЯ</h1>
    <div class="meta">Накладная № {{ invoice_id }} от {{ date }}</div>
    <div class="meta">Контрагент: <strong>{{ company }}</strong></div>
  </div>

  <table>
    <thead>
      <tr>
        <th style="width: 5%;">№</th>
        <th>Наименование товара</th>
        <th style="width: 14%;">Кол-во</th>
        <th style="width: 18%;">Цена за ед.</th>
        <th style="width: 18%;">Сумма</th>
      </tr>
    </thead>
    <tbody>
      <tr>
        <td class="num">1</td>
        <td>{{ item1 }}</td>
        <td class="num">{{ qty1 }}</td>
        <td class="num">{{ unit_price1 }}</td>
        <td class="num">{{ line_total1 }}</td>
      </tr>
      <tr>
        <td class="num">2</td>
        <td>{{ item2 }}</td>
        <td class="num">{{ qty2 }}</td>
        <td class="num">{{ unit_price2 }}</td>
        <td class="num">{{ line_total2 }}</td>
      </tr>
      <tr>
        <td class="num">3</td>
        <td>{{ item3 }}</td>
        <td class="num">{{ qty3 }}</td>
        <td class="num">{{ unit_price3 }}</td>
        <td class="num">{{ line_total3 }}</td>
      </tr>
      <tr class="total-row">
        <td colspan="4" class="num">Итого за всю покупку:</td>
        <td class="num">{{ total }}</td>
      </tr>
    </tbody>
  </table>

  <div class="footer">Сформировано автоматически. Документ № {{ invoice_id }}.</div>
</body>
</html>
'''

CSV_CHECKS_DETAILED = r'''
invoice_id;date;company;item1;qty1;unit_price1;item2;qty2;unit_price2;item3;qty3;unit_price3;total
INV-001;17.12.2026;ООО "Ромашка";Бумага А4;2;350,00;Ручка шариковая;10;25,00;Папка-скоросшиватель;5;60,00;1250,00
INV-002;18.12.2026;ИП Иванов;Картридж лазерный;1;4200,00;Бумага А4;3;350,00;Степлер;2;480,00;6210,00
INV-003;19.12.2026;ООО "Снабжение";Тонер для принтера;2;1800,00;Маркеры набор;4;320,00;Блокнот А5;12;90,00;5960,00
INV-004;20.12.2026;ООО "Транзит";Скотч упаковочный;6;85,00;Стрейч-плёнка;2;750,00;Коробка картонная;20;45,00;2910,00
INV-005;21.12.2026;ИП Петров;Клавиатура;1;1900,00;Мышь беспроводная;2;850,00;USB-кабель;3;250,00;4350,00
'''

CSV_AKT = r'''
invoice_id;date;company;item1;qty1;unit_price1;item2;qty2;unit_price2;item3;qty3;unit_price3;total
АКТ-001;17.12.2026;ООО "Ромашка";Консультация;2;3000,00;Настройка ПО;1;5000,00;Обучение персонала;1;4000,00;15000,00
АКТ-002;18.12.2026;ИП Иванов;Диагностика;1;2500,00;Ремонт оборудования;3;7000,00;Запчасти;2;2000,00;27500,00
АКТ-003;19.12.2026;ООО "Вектор";Разработка макета;1;8000,00;Правки дизайна;2;1500,00;Верстка;1;4500,00;15500,00
АКТ-004;20.12.2026;ООО "Альфа";Монтаж;4;2500,00;Кабель;10;300,00;Настройка сети;1;3500,00;16500,00
АКТ-005;21.12.2026;ИП Сидоров;Уборка помещения;2;2000,00;Вывоз мусора;1;3500,00;Мойка окон;5;500,00;10000,00
'''

CSV_TTN = r'''
invoice_id;date;company;item1;qty1;unit_price1;item2;qty2;unit_price2;item3;qty3;unit_price3;total
ТТН-001;17.12.2026;ООО "Транзит";Песок строительный;5;800,00;Щебень;3;1200,00;Цемент;4;550,00;9800,00
ТТН-002;18.12.2026;ООО "Логистик";Кирпич облицовочный;200;25,00;Смесь кладочная;10;450,00;Арматура;20;145,00;12400,00
ТТН-003;19.12.2026;ООО "ГрузСервис";Доска обрезная;30;350,00;Фанера;10;900,00;Саморезы;50;40,00;21500,00
ТТН-004;20.12.2026;ИП Карпов;Краска фасадная;8;650,00;Грунтовка;5;420,00;Валик малярный;6;150,00;8200,00
ТТН-005;21.12.2026;ООО "СтройБаза";Труба ПВХ;12;320,00;Фитинги комплект;4;560,00;Клей сантехнический;3;280,00;6920,00
'''

CSV_NAKLADNAYA = r'''
invoice_id;date;company;item1;qty1;unit_price1;item2;qty2;unit_price2;item3;qty3;unit_price3;total
Н-001;17.12.2026;ООО "Снабжение";Бумага офисная;20;350,00;Картридж;3;8500,00;Папки архивные;50;220,00;43500,00
Н-002;18.12.2026;ИП Петров;Ручки;100;12,00;Карандаши;50;8,00;Блокноты;40;140,00;7200,00
Н-003;19.12.2026;ООО "ОфисПлюс";Стул офисный;4;4500,00;Стол рабочий;2;9500,00;Лампа настольная;4;1200,00;41800,00
Н-004;20.12.2026;ООО "Меркурий";Монитор;2;18500,00;Клавиатура;2;1900,00;Коврик для мыши;2;350,00;41500,00
Н-005;21.12.2026;ИП Смирнов;Вода питьевая 19л;10;280,00;Стаканы одноразовые;20;60,00;Чай пакетированный;5;180,00;4900,00
'''


def create_all():
    print("=" * 60)
    print("  СОЗДАНИЕ ПРОЕКТА PDF_checkmaker")
    print(f"  Путь: {PROJECT_ROOT}")
    print("=" * 60)

    # Папки
    print("\n── Папки ──")
    create_structure()

    # Основные файлы
    print("\n── Файлы ──")
    write_file(PROJECT_ROOT / "generate_pdfs.py", GENERATE_PDFS_PY)
    write_file(PROJECT_ROOT / "requirements.txt", REQUIREMENTS)
    write_file(PROJECT_ROOT / "README.md", README_MD)

    # Шаблоны
    print("\n── HTML-шаблоны ──")
    write_file(PROJECT_ROOT / "templates" / "chek_akt.html", TEMPLATE_AKT)
    write_file(PROJECT_ROOT / "templates" / "chek_ttn.html", TEMPLATE_TTN)
    write_file(PROJECT_ROOT / "templates" / "chek_nakladnaya.html", TEMPLATE_NAKLADNAYA)

    # CSV-данные
    print("\n── CSV-данные ──")
    write_file(PROJECT_ROOT / "data" / "checks_detailed.csv", CSV_CHECKS_DETAILED)
    write_file(PROJECT_ROOT / "data" / "akt" / "data.csv", CSV_AKT)
    write_file(PROJECT_ROOT / "data" / "ttn" / "data.csv", CSV_TTN)
    write_file(PROJECT_ROOT / "data" / "nakladnaya" / "data.csv", CSV_NAKLADNAYA)

    # Итог
    print("\n" + "=" * 60)
    print("  ПРОЕКТ СОЗДАН!")
    print(f"  {PROJECT_ROOT}")
    print("=" * 60)
    print("""
  Готово. Дальше:
    1) pip install -r requirements.txt
    2) (Windows) set WEASYPRINT_DLL_DIRECTORIES=C:\\msys64\\ucrt64\\bin
    3) python generate_pdfs.py
""")


if __name__ == "__main__":
    create_all()
