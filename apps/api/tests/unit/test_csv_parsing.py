import pytest

from app.services.uploads import (
    MAX_ROWS,
    CsvFormatError,
    parse_leads_csv,
    parse_suppressions_csv,
)


def _csv(text: str) -> bytes:
    return text.strip().encode()


def test_parses_aliased_headers_and_normalises() -> None:
    parsed = parse_leads_csv(
        _csv(
            """
First Name,Last Name,Job Title,Company,Website,Email Address,LinkedIn URL,# Employees,Country
Jane,Doe,VP Sales,Acme,https://www.acme.com,Jane@Acme.com,linkedin.com/in/jane/,"1,200",USA
"""
        )
    )
    assert parsed.errors == []
    [(row_no, lead)] = parsed.rows
    assert row_no == 1
    assert lead.first_name == "Jane" and lead.title == "VP Sales"
    assert lead.company_domain == "acme.com"
    assert lead.email == "jane@acme.com"
    assert lead.linkedin_url == "https://www.linkedin.com/in/jane"
    assert lead.company_size == 1200
    assert lead.location == "USA"


def test_row_errors_are_collected_not_fatal() -> None:
    parsed = parse_leads_csv(
        _csv(
            """
email,linkedin_url,company_size
ok@acme.com,,
not-an-email,,
,https://example.com/x,
,,
,,lots
a@b.com,,51-200
"""
        )
    )
    assert [r for r, _ in parsed.rows] == [1, 6]
    assert parsed.rows[1][1].company_size == 200
    assert [e.row for e in parsed.errors] == [2, 3, 5]  # row 4 is blank and skipped


def test_needs_email_linkedin_or_a_name_and_company() -> None:
    parsed = parse_leads_csv(_csv("first_name,email\nJane,"))
    assert parsed.rows == [] and "full name and company" in parsed.errors[0].error
    # No email or LinkedIn, but enough to look the email up later.
    found = parse_leads_csv(
        _csv("first_name,last_name,company,website\nJane,Doe,Acme,\nJohn,Roe,,beta.example")
    )
    assert found.errors == [] and len(found.rows) == 2
    half = parse_leads_csv(_csv("first_name,company\nJane,Acme"))
    assert half.rows == []  # a last name is needed too


def test_windows_1252_and_bom() -> None:
    parsed = parse_leads_csv("first_name,email\nJosé,j@acme.com".encode("cp1252"))
    assert parsed.rows[0][1].first_name == "José"
    parsed = parse_leads_csv("\ufefffirst_name,email\nJo,j@acme.com".encode())
    assert parsed.rows[0][1].first_name == "Jo"


def test_unrecognised_headers_rejected() -> None:
    with pytest.raises(CsvFormatError, match="No recognised columns"):
        parse_leads_csv(_csv("foo,bar\n1,2"))


def test_empty_file_rejected() -> None:
    with pytest.raises(CsvFormatError):
        parse_leads_csv(b"")


def test_row_limit() -> None:
    body = "email\n" + "\n".join(f"u{i}@acme.com" for i in range(MAX_ROWS + 1))
    with pytest.raises(CsvFormatError, match="more than"):
        parse_leads_csv(body.encode())


def test_long_text_is_truncated() -> None:
    parsed = parse_leads_csv(_csv(f"email,title\na@acme.com,{'x' * 500}"))
    assert len(parsed.rows[0][1].title or "") == 200


def test_suppressions_split_each_cell() -> None:
    parsed = parse_suppressions_csv(
        _csv("email,domain,linkedin\nA@x.com,rival.com,\n,,linkedin.com/in/bob\n,,")
    )
    targets = [t for _, t in parsed.rows]
    assert [(t.email, t.domain, t.linkedin_url) for t in targets] == [
        ("a@x.com", None, None),
        (None, "rival.com", None),
        (None, None, "https://www.linkedin.com/in/bob"),
    ]
    assert parsed.errors == []
