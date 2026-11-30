"""Excel (.xlsx) editing operations and a cell-addressed view for the agent."""

import io
import re
from typing import Annotated, Any, Literal

import openpyxl
from openpyxl.utils import get_column_letter
from pydantic import BaseModel, Field

CellValue = str | int | float | bool | None
_CELL_REF = re.compile(r"^[A-Za-z]{1,3}[1-9][0-9]{0,6}$")
MAX_VIEW_ROWS = 500
MAX_VIEW_COLUMNS = 50


class SetCell(BaseModel):
    """Set one cell. Strings starting with '=' are formulas."""

    op: Literal["set_cell"] = "set_cell"
    sheet: str | None = Field(default=None, description="Sheet name; omit for the first sheet")
    cell: str = Field(description="A1-style reference, e.g. 'B3'")
    value: CellValue


class AppendRow(BaseModel):
    """Append a row after the last used row."""

    op: Literal["append_row"] = "append_row"
    sheet: str | None = None
    values: list[CellValue]


class DeleteRows(BaseModel):
    """Delete ``count`` rows starting at 1-based ``start_row``."""

    op: Literal["delete_rows"] = "delete_rows"
    sheet: str | None = None
    start_row: int = Field(ge=1)
    count: int = Field(default=1, ge=1)


class AddSheet(BaseModel):
    """Add an empty sheet."""

    op: Literal["add_sheet"] = "add_sheet"
    name: str = Field(min_length=1, max_length=31)


class RenameSheet(BaseModel):
    """Rename a sheet."""

    op: Literal["rename_sheet"] = "rename_sheet"
    sheet: str
    new_name: str = Field(min_length=1, max_length=31)


XlsxOp = Annotated[
    SetCell | AppendRow | DeleteRows | AddSheet | RenameSheet, Field(discriminator="op")
]


def apply_xlsx_ops(data: bytes, ops: list[XlsxOp]) -> tuple[bytes, str]:
    """Apply ``ops`` in order. Returns the new file and a summary; ``ValueError`` on failure."""
    workbook = openpyxl.load_workbook(io.BytesIO(data))
    try:
        summaries = [_apply(workbook, op) for op in ops]
        buffer = io.BytesIO()
        workbook.save(buffer)
    finally:
        workbook.close()
    return buffer.getvalue(), "; ".join(summaries)


def _apply(workbook: Any, op: XlsxOp) -> str:
    if isinstance(op, SetCell):
        if not _CELL_REF.fullmatch(op.cell):
            raise ValueError(f"invalid cell reference {op.cell!r}")
        _sheet(workbook, op.sheet)[op.cell.upper()] = op.value
        return f"set {op.cell.upper()}"
    if isinstance(op, AppendRow):
        sheet = _sheet(workbook, op.sheet)
        sheet.append(op.values)
        return f"appended row {sheet.max_row}"
    if isinstance(op, DeleteRows):
        _sheet(workbook, op.sheet).delete_rows(op.start_row, op.count)
        return f"deleted {op.count} row(s) from row {op.start_row}"
    if isinstance(op, AddSheet):
        if op.name in workbook.sheetnames:
            raise ValueError(f"sheet {op.name!r} already exists")
        workbook.create_sheet(op.name)
        return f"added sheet {op.name!r}"
    sheet = _sheet(workbook, op.sheet)
    if op.new_name in workbook.sheetnames:
        raise ValueError(f"sheet {op.new_name!r} already exists")
    sheet.title = op.new_name
    return f"renamed sheet {op.sheet!r} to {op.new_name!r}"


def _sheet(workbook: Any, name: str | None) -> Any:
    if name is None:
        return workbook.worksheets[0]
    if name not in workbook.sheetnames:
        raise ValueError(f"sheet {name!r} not found; sheets: {', '.join(workbook.sheetnames)}")
    return workbook[name]


def sheet_views(data: bytes) -> list[tuple[str, str]]:
    """(sheet name, text) per sheet, with row numbers and column letters so cells can be named."""
    workbook = openpyxl.load_workbook(io.BytesIO(data), read_only=True)
    try:
        return [(sheet.title, _view(sheet)) for sheet in workbook.worksheets]
    finally:
        workbook.close()


def _view(sheet: Any) -> str:
    rows = []
    width = 0
    for number, row in enumerate(
        sheet.iter_rows(max_row=MAX_VIEW_ROWS, max_col=MAX_VIEW_COLUMNS, values_only=True), start=1
    ):
        values = ["" if v is None else str(v) for v in row]
        while values and not values[-1]:
            values.pop()
        if values:
            rows.append(f"{number} | " + " | ".join(values))
            width = max(width, len(values))
    if not rows:
        return "(empty sheet)"
    header = "row | " + " | ".join(get_column_letter(i) for i in range(1, width + 1))
    return "\n".join([header, *rows])
