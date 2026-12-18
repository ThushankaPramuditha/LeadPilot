import pytest

from app.services.urls import (
    email_domain,
    normalize_domain,
    normalize_email,
    normalize_linkedin_url,
)


@pytest.mark.parametrize(
    "raw",
    [
        "https://www.linkedin.com/in/jane-doe",
        "https://www.linkedin.com/in/jane-doe/",
        "http://linkedin.com/in/Jane-Doe",
        "linkedin.com/in/jane-doe?utm_source=x",
        "https://uk.linkedin.com/in/jane-doe/#about",
        "  HTTPS://WWW.LINKEDIN.COM/IN/JANE-DOE/  ",
    ],
)
def test_linkedin_variants_collapse(raw: str) -> None:
    assert normalize_linkedin_url(raw) == "https://www.linkedin.com/in/jane-doe"


@pytest.mark.parametrize("raw", ["https://example.com/in/x", "https://www.linkedin.com/", "x"])
def test_linkedin_rejects_non_profiles(raw: str) -> None:
    with pytest.raises(ValueError):
        normalize_linkedin_url(raw)


@pytest.mark.parametrize("raw", [None, "", "   "])
def test_empty_values_are_none(raw: str | None) -> None:
    assert normalize_linkedin_url(raw) is None
    assert normalize_email(raw) is None
    assert normalize_domain(raw) is None


def test_email() -> None:
    assert normalize_email("  Jane.Doe@Acme.COM ") == "jane.doe@acme.com"
    assert email_domain("jane@acme.com") == "acme.com"
    for bad in ["jane", "jane@", "@acme.com", "jane@acme", "a b@acme.com"]:
        with pytest.raises(ValueError):
            normalize_email(bad)


@pytest.mark.parametrize(
    "raw", ["acme.com", "www.acme.com", "https://www.Acme.com/about", "ACME.COM.", "acme.com:443"]
)
def test_domain(raw: str) -> None:
    assert normalize_domain(raw) == "acme.com"


def test_domain_rejects_garbage() -> None:
    with pytest.raises(ValueError):
        normalize_domain("localhost")
