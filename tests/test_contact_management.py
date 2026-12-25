from modules.contact_manager import remove_contacts


def test_remove_contacts_is_case_insensitive_and_removes_all_duplicates():
    assert remove_contacts(
        ["person@example.com", "PERSON@example.com", "keep@example.com"],
        ["person@EXAMPLE.com"],
    ) == ["keep@example.com"]


def test_remove_contacts_with_no_selection_preserves_imported_list():
    imported = ["first@example.com", "second@example.com"]
    assert remove_contacts(imported, []) == imported
