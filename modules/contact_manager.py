from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import pandas as pd
from openpyxl.utils.exceptions import InvalidFileException

from modules.email_validator import normalize_email


class ContactImportError(ValueError):
    pass


@dataclass(frozen=True)
class ContactImport:
    headers: tuple[str, ...]
    rows: tuple[str, ...]
    suggested_column: str | None


@dataclass(frozen=True)
class ContactReport:
    valid: tuple[str, ...]
    invalid: tuple[str, ...]
    duplicates: tuple[str, ...]


def _read_frame(filename: str, contents: bytes, max_bytes: int, max_rows: int) -> pd.DataFrame:
    if len(contents) > max_bytes:
        raise ContactImportError(f"File exceeds the {max_bytes // (1024 * 1024)} MB upload limit.")
    suffix = Path(filename).suffix.lower()
    try:
        if suffix == ".csv":
            frame = pd.read_csv(io.BytesIO(contents), dtype=str, keep_default_na=False, encoding="utf-8-sig")
        elif suffix == ".xlsx":
            frame = pd.read_excel(io.BytesIO(contents), dtype=str, keep_default_na=False, engine="openpyxl")
        else:
            raise ContactImportError("Only .csv and .xlsx files are supported.")
    except ContactImportError:
        raise
    except (
        ValueError,
        OSError,
        UnicodeError,
        pd.errors.ParserError,
        zipfile.BadZipFile,
        InvalidFileException,
    ) as error:
        raise ContactImportError(f"Could not read the file: {error}") from error
    if len(frame.index) > max_rows:
        raise ContactImportError(f"File contains more than the {max_rows:,} recipient limit.")
    if len(frame.columns) == 0:
        raise ContactImportError("The file does not contain any columns.")
    return frame.fillna("")


def _suggest_column(frame: pd.DataFrame) -> str | None:
    scored: list[tuple[int, str]] = []
    for column in frame.columns:
        label = str(column)
        score = 2 if "email" in label.lower() or "e-mail" in label.lower() else 0
        values = [str(value).strip() for value in frame[column].head(100) if str(value).strip()]
        if values:
            score += sum(normalize_email(value) is not None for value in values)
        if score:
            scored.append((score, label))
    return max(scored, default=(0, None))[1]


def read_contacts_file(filename: str, contents: bytes, max_bytes: int, max_rows: int) -> ContactImport:
    frame = _read_frame(filename, contents, max_bytes, max_rows)
    headers = tuple(str(column) for column in frame.columns)
    suggested = _suggest_column(frame)
    rows = tuple(str(value).strip() for value in frame[suggested] if str(value).strip()) if suggested else ()
    return ContactImport(headers=headers, rows=rows, suggested_column=suggested)


def contacts_from_column(filename: str, contents: bytes, column: str, max_bytes: int, max_rows: int) -> tuple[str, ...]:
    frame = _read_frame(filename, contents, max_bytes, max_rows)
    if column not in [str(item) for item in frame.columns]:
        raise ContactImportError("Selected email column is not present in the file.")
    actual_column = next(item for item in frame.columns if str(item) == column)
    return tuple(str(value).strip() for value in frame[actual_column] if str(value).strip())


def parse_manual_contacts(text: str) -> tuple[str, ...]:
    normalized = text.replace(";", "\n").replace(",", "\n")
    return tuple(part.strip() for part in normalized.splitlines() if part.strip())


def review_contacts(values: Iterable[object]) -> ContactReport:
    valid: list[str] = []
    invalid: list[str] = []
    duplicates: list[str] = []
    seen: set[str] = set()
    for value in values:
        raw = str(value).strip()
        if not raw:
            continue
        normalized = normalize_email(raw)
        if normalized is None:
            invalid.append(raw)
        elif normalized in seen:
            duplicates.append(raw)
        else:
            seen.add(normalized)
            valid.append(normalized)
    return ContactReport(tuple(valid), tuple(invalid), tuple(duplicates))


def remove_contacts(values: Iterable[str], removed: Iterable[str]) -> list[str]:
    removed_normalized = {value.strip().casefold() for value in removed}
    return [value for value in values if value.strip().casefold() not in removed_normalized]
