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
