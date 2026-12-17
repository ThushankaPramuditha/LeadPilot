"""CSV ingestion for leads and suppression lists (POST /uploads/*).

Parsing is pure (``parse_*``); importing writes to the database (``import_*``).
Header names are matched loosely: case, spaces, dashes and underscores are ignored,
and common aliases are accepted (see ``LEAD_COLUMNS``).
"""

import csv
import io
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import audit
from app.core.tenancy import TenantContext
from app.models.enums import LeadSourceKind, LeadStatus, SuppressionReason
from app.models.lead import Lead
from app.models.lead_status_history import LeadStatusHistory
from app.services.dedupe import existing_identities
from app.services.suppression import SuppressionTarget, add_suppressions
from app.services.urls import normalize_domain, normalize_email, normalize_linkedin_url

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_ROWS = 10_000
MAX_REPORTED_ERRORS = 100


class CsvFormatError(ValueError):
    """The file as a whole is unusable (encoding, no header, too many rows)."""


# canonical field -> accepted header spellings (already squashed: lowercase, no separators)
LEAD_COLUMNS: dict[str, tuple[str, ...]] = {
    "first_name": ("firstname", "first", "givenname"),
    "last_name": ("lastname", "last", "surname", "familyname"),
    "title": ("title", "jobtitle", "position", "role"),
    "company_name": ("companyname", "company", "organization", "organisation", "account"),
    "company_domain": ("companydomain", "domain", "website", "companywebsite"),
    "email": ("email", "emailaddress", "workemail", "businessemail"),
    "linkedin_url": ("linkedinurl", "linkedin", "linkedinprofile", "personlinkedinurl"),
    "seniority": ("seniority", "level"),
    "industry": ("industry",),
    "company_size": ("companysize", "employees", "employeecount", "numberofemployees", "size"),
    "location": ("location", "country", "city", "region"),
}

SUPPRESSION_COLUMNS: dict[str, tuple[str, ...]] = {
    "email": LEAD_COLUMNS["email"],
    "domain": ("domain", "website", "companydomain"),
    "linkedin_url": LEAD_COLUMNS["linkedin_url"],
}

_TEXT_LIMITS = {
    "first_name": 100,
    "last_name": 100,
    "title": 200,
    "company_name": 200,
    "seniority": 50,
    "industry": 100,
    "location": 200,
}


@dataclass(frozen=True)
class RowError:
    row: int  # 1-based data row number (header excluded)
    error: str


@dataclass
class ParsedRows[T]:
    rows: list[tuple[int, T]] = field(default_factory=list)
    errors: list[RowError] = field(default_factory=list)


@dataclass(frozen=True)
class LeadInput:
    first_name: str | None = None
    last_name: str | None = None
    title: str | None = None
    company_name: str | None = None
    company_domain: str | None = None
    email: str | None = None
    linkedin_url: str | None = None
    seniority: str | None = None
    industry: str | None = None
    company_size: int | None = None
    location: str | None = None


@dataclass
class ImportResult:
    created: int = 0
    duplicates: int = 0
    invalid: int = 0
    errors: list[RowError] = field(default_factory=list)


# ---------------------------------------------------------------- parsing


def _squash(header: str) -> str:
    return "".join(ch for ch in header.casefold() if ch.isalnum())


def _decode(content: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise CsvFormatError("File is not UTF-8 or Windows-1252 text")


def _read_csv(
    content: bytes, columns: dict[str, tuple[str, ...]]
) -> Iterator[tuple[int, dict[str, str]]]:
    if len(content) > MAX_UPLOAD_BYTES:
        raise CsvFormatError(f"File is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB")
    reader = csv.reader(io.StringIO(_decode(content)))
    header = next(reader, None)
    if not header:
        raise CsvFormatError("File is empty")

    index: dict[str, int] = {}
    for i, name in enumerate(header):
        squashed = _squash(name)
        for canonical, aliases in columns.items():
            if canonical not in index and (squashed == _squash(canonical) or squashed in aliases):
                index[canonical] = i
                break
    if not index:
        raise CsvFormatError(
            "No recognised columns. Expected some of: " + ", ".join(columns.keys())
        )

    for row_no, values in enumerate(reader, start=1):
        if row_no > MAX_ROWS:
            raise CsvFormatError(f"File has more than {MAX_ROWS} rows")
        if not any(v.strip() for v in values):
            continue
        yield row_no, {k: values[i].strip() for k, i in index.items() if i < len(values)}


def _text(raw: dict[str, str], key: str) -> str | None:
    value = raw.get(key) or None
    return value[: _TEXT_LIMITS[key]] if value else None


def _company_size(value: str | None) -> int | None:
    """'250', '1,200', '51-200' (upper bound), '10000+' -> int."""
    if not value:
        return None
    cleaned = value.replace(",", "").replace("+", "").strip()
    upper = cleaned.split("-")[-1].strip()
    if not upper.isdigit():
        raise ValueError(f"invalid company size: {value!r}")
    return int(upper)


def parse_leads_csv(content: bytes) -> ParsedRows[LeadInput]:
    parsed: ParsedRows[LeadInput] = ParsedRows()
    for row_no, raw in _read_csv(content, LEAD_COLUMNS):
        try:
            lead = LeadInput(
                first_name=_text(raw, "first_name"),
                last_name=_text(raw, "last_name"),
                title=_text(raw, "title"),
                company_name=_text(raw, "company_name"),
                company_domain=normalize_domain(raw.get("company_domain")),
                email=normalize_email(raw.get("email")),
                linkedin_url=normalize_linkedin_url(raw.get("linkedin_url")),
                seniority=_text(raw, "seniority"),
                industry=_text(raw, "industry"),
                company_size=_company_size(raw.get("company_size")),
                location=_text(raw, "location"),
            )
        except ValueError as exc:
            parsed.errors.append(RowError(row_no, str(exc)))
            continue
        if not lead.email and not lead.linkedin_url:
            parsed.errors.append(RowError(row_no, "row needs an email or a LinkedIn URL"))
            continue
        parsed.rows.append((row_no, lead))
    return parsed


def parse_suppressions_csv(content: bytes) -> ParsedRows[SuppressionTarget]:
    """Each non-empty email / domain / LinkedIn cell becomes its own suppression."""
    parsed: ParsedRows[SuppressionTarget] = ParsedRows()
    for row_no, raw in _read_csv(content, SUPPRESSION_COLUMNS):
        try:
            targets = [
                SuppressionTarget(email=normalize_email(raw.get("email"))),
                SuppressionTarget(domain=normalize_domain(raw.get("domain"))),
                SuppressionTarget(linkedin_url=normalize_linkedin_url(raw.get("linkedin_url"))),
            ]
        except ValueError as exc:
            parsed.errors.append(RowError(row_no, str(exc)))
            continue
        found = [t for t in targets if t.email or t.domain or t.linkedin_url]
        if not found:
            parsed.errors.append(RowError(row_no, "row needs an email, domain or LinkedIn URL"))
            continue
        parsed.rows.extend((row_no, t) for t in found)
    return parsed


# ---------------------------------------------------------------- importing


async def import_leads(
    db: AsyncSession,
    ctx: TenantContext,
    parsed: ParsedRows[LeadInput],
    filename: str,
    actor: str,
) -> ImportResult:
    """Create `new` leads. Duplicates (in the file or already stored) are skipped and counted."""
    result = ImportResult(invalid=len(parsed.errors), errors=parsed.errors[:MAX_REPORTED_ERRORS])

    emails = {lead.email for _, lead in parsed.rows if lead.email}
    urls = {lead.linkedin_url for _, lead in parsed.rows if lead.linkedin_url}
    seen_emails, seen_urls = await existing_identities(db, ctx, emails, urls)

    to_insert: list[dict[str, Any]] = []
    for row_no, lead in parsed.rows:
        if (lead.email and lead.email in seen_emails) or (
            lead.linkedin_url and lead.linkedin_url in seen_urls
        ):
            result.duplicates += 1
            continue
        if lead.email:
            seen_emails.add(lead.email)
        if lead.linkedin_url:
            seen_urls.add(lead.linkedin_url)
        to_insert.append(
            {
                **lead.__dict__,
                "id": uuid.uuid4(),
                "client_id": ctx.client_id,
                "source": LeadSourceKind.CSV,
                "source_ref": f"{filename[:200]}#row{row_no}",
                "status": LeadStatus.NEW,
            }
        )

    for start in range(0, len(to_insert), 1000):
        chunk = to_insert[start : start + 1000]
        # DO NOTHING also covers a concurrent upload inserting the same identity.
        inserted = (
            await db.scalars(insert(Lead).values(chunk).on_conflict_do_nothing().returning(Lead.id))
        ).all()
        result.created += len(inserted)
        result.duplicates += len(chunk) - len(inserted)
        if inserted:
            await db.execute(
                insert(LeadStatusHistory).values(
                    [
                        {
                            "id": uuid.uuid4(),
                            "client_id": ctx.client_id,
                            "lead_id": lead_id,
                            "from_status": None,
                            "to_status": LeadStatus.NEW,
                            "reason": f"imported from {filename[:200]}",
                            "actor": actor,
                        }
                        for lead_id in inserted
                    ]
                )
            )
    audit.record(
        db,
        ctx,
        "leads.imported",
        target_type="upload",
        target_id=filename[:100],
        details={
            "created": result.created,
            "duplicates": result.duplicates,
            "invalid": result.invalid,
        },
    )
    await db.commit()
    return result


async def import_suppressions(
    db: AsyncSession,
    ctx: TenantContext,
    parsed: ParsedRows[SuppressionTarget],
    reason: SuppressionReason,
) -> ImportResult:
    created, duplicates = await add_suppressions(db, ctx, (t for _, t in parsed.rows), reason)
    result = ImportResult(
        created=created,
        duplicates=duplicates + (len(parsed.rows) - len({t for _, t in parsed.rows})),
        invalid=len(parsed.errors),
        errors=parsed.errors[:MAX_REPORTED_ERRORS],
    )
    audit.record(
        db,
        ctx,
        "suppressions.imported",
        target_type="upload",
        details={
            "reason": reason.value,
            "created": result.created,
            "duplicates": result.duplicates,
            "invalid": result.invalid,
        },
    )
    await db.commit()
    return result


__all__ = [
    "CsvFormatError",
    "ImportResult",
    "LeadInput",
    "RowError",
    "import_leads",
    "import_suppressions",
    "parse_leads_csv",
    "parse_suppressions_csv",
]
