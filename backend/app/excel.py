"""Excel in and out: list exports, and reading the NCCF rate sheet."""
import io
import re
from decimal import Decimal, InvalidOperation

import openpyxl
from fastapi import Response
from openpyxl.styles import Font

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

# The rate sheet was pasted from a PDF: some letters are Cyrillic look-alikes ("РОНА" for POHA,
# "З" for 3). Swap them for Latin so names match what people type and search for.
CYRILLIC = str.maketrans("АВСЕЗНКМОРТХаеорсху", "ABCE3HKMOPTXaeopcxy")


def clean_name(s) -> str:
    return re.sub(r"\s+", " ", str(s).translate(CYRILLIC)).strip().upper()


def xlsx_response(filename: str, headers: list[str], rows: list[list]) -> Response:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(headers)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for row in rows:
        ws.append(row)
    for col in ws.columns:
        width = max(len(str(c.value or "")) for c in col)
        ws.column_dimensions[col[0].column_letter].width = min(max(width + 2, 8), 60)
    ws.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return Response(
        buf.getvalue(), media_type=XLSX,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _decimal(v) -> Decimal | None:
    try:
        return Decimal(str(v).strip()) if v not in (None, "") else None
    except InvalidOperation:
        return None


def read_rate_sheet(fileobj) -> tuple[list[dict], list[str]]:
    """Rows of the rate sheet as dicts, plus a note for every row that was skipped.

    Finds the sheet named like "RATE SHEET 26-28" and the header row with an HSN column,
    then reads columns by their header, so a moved column does not break the import.
    """
    try:
        wb = openpyxl.load_workbook(fileobj, data_only=True, read_only=True)
    except Exception as e:  # a PDF or a .xls renamed to .xlsx, say
        raise ValueError(f"Not a readable .xlsx file ({e.__class__.__name__})") from e
    ws = next((wb[n] for n in wb.sheetnames if "RATE" in n.upper()), wb.active)
    rows = ws.iter_rows(values_only=True)
    for header in rows:
        cols = [str(c or "").strip().upper() for c in header]
        if any("HSN" in c for c in cols):
            break
    else:
        raise ValueError(f"Sheet '{ws.title}' has no header row with an HSN column")

    def col(*names):
        return next((i for i, c in enumerate(cols) if any(n in c for n in names)), None)

    idx = {
        "name": col("DESCRIPTION", "ITEM"), "hsn": col("HSN"), "gst": col("GST"),
        "unit": col("UNIT"), "rate": col("RATE"), "vendor": col("VENDOR"),
    }
    if idx["name"] is None or idx["rate"] is None:
        raise ValueError(f"Sheet '{ws.title}' needs an item description column and a Rate column")

    out, skipped = [], []
    for r in rows:
        def get(k):
            i = idx[k]
            return r[i] if i is not None and i < len(r) else None

        name = get("name")
        if not name or not str(name).strip():
            continue
        rate = _decimal(get("rate"))
        if rate is None:
            skipped.append(f"{clean_name(name)}: no rate")
            continue
        hsn = str(get("hsn")).strip() if get("hsn") is not None else None
        if hsn and hsn.isdigit() and len(hsn) % 2:
            hsn = "0" + hsn  # Excel dropped the leading zero of e.g. 07099900
        gst = _decimal(get("gst")) or Decimal(0)
        if 0 < gst < 1:
            gst *= 100  # the sheet holds 5% as 0.05
        vendor = get("vendor")
        out.append({
            "name": clean_name(name),
            "hsn": hsn,
            "gst_rate": gst.quantize(Decimal("0.01")),
            "unit": str(get("unit") or "NOS").strip().upper(),
            "rate": rate,
            "vendor": str(vendor).strip() if vendor else None,
        })
    return out, skipped
