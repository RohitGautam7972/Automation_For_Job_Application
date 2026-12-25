from __future__ import annotations

import io

import pandas as pd
import pytest

from modules.contact_manager import ContactImportError, contacts_from_column, read_contacts_file


def test_csv_import_suggests_email_column_and_ignores_empty_rows():
    content = b"Name,Work Email\nA,a@example.com\nB,\n"
    result = read_contacts_file("contacts.csv", content, 1024, 10)
    assert result.suggested_column == "Work Email"
    assert result.rows == ("a@example.com",)
    assert contacts_from_column("contacts.csv", content, "Name", 1024, 10) == ("A", "B")


def test_xlsx_import_and_file_validation():
    buffer = io.BytesIO()
    pd.DataFrame({"email": ["a@example.com"]}).to_excel(buffer, index=False)
    result = read_contacts_file("contacts.xlsx", buffer.getvalue(), 1024 * 10, 10)
    assert result.rows == ("a@example.com",)
    with pytest.raises(ContactImportError, match="Only .csv and .xlsx"):
        read_contacts_file("contacts.xls", b"", 1024, 10)
    with pytest.raises(ContactImportError, match="Could not read the file"):
        read_contacts_file("broken.xlsx", b"not an excel workbook", 1024, 10)
    with pytest.raises(ContactImportError, match="upload limit"):
        read_contacts_file("contacts.csv", b"a" * 2048, 1024, 10)
