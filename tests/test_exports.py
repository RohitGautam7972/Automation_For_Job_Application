from components.shared import safe_csv_value


def test_csv_exports_escape_excel_formulas_without_changing_normal_text():
    assert safe_csv_value("=HYPERLINK(\"https://example.com\")").startswith("'=")
    assert safe_csv_value("  +1+1").startswith("'")
    assert safe_csv_value("person@example.com") == "person@example.com"
