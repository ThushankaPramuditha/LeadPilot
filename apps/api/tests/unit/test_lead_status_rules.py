"""§6.1 transition table, plus a guard that nothing else assigns lead.status."""

import re
from pathlib import Path

from app.models.enums import LeadStatus as S
from app.services.lead_status import ALLOWED, can_transition

APP_DIR = Path(__file__).resolve().parents[2] / "app"


def test_every_status_has_rules() -> None:
    assert set(ALLOWED) == set(S)


def test_table_matches_architecture() -> None:
    expected = {
        (S.NEW, S.VERIFIED), (S.NEW, S.REJECTED),
        (S.VERIFIED, S.QUALIFIED), (S.VERIFIED, S.REJECTED),
        (S.QUALIFIED, S.RESEARCHED), (S.QUALIFIED, S.REJECTED),
        (S.RESEARCHED, S.APPROVED), (S.RESEARCHED, S.REJECTED),
        (S.APPROVED, S.IN_SEQUENCE), (S.APPROVED, S.REJECTED),
        (S.IN_SEQUENCE, S.REPLIED), (S.IN_SEQUENCE, S.CLOSED),
        (S.REPLIED, S.INTERESTED), (S.REPLIED, S.NOT_NOW), (S.REPLIED, S.CLOSED),
    }  # fmt: skip
    actual = {(a, b) for a, targets in ALLOWED.items() for b in targets}
    assert actual == expected


def test_terminal_states() -> None:
    for terminal in (S.REJECTED, S.CLOSED):
        assert not ALLOWED[terminal]
    assert not can_transition(S.NEW, S.APPROVED)


def test_status_only_assigned_in_lead_status_service() -> None:
    pattern = re.compile(r"\blead\.status\s*=(?!=)")
    offenders = [
        str(path.relative_to(APP_DIR))
        for path in APP_DIR.rglob("*.py")
        if path.name != "lead_status.py" and pattern.search(path.read_text(encoding="utf-8"))
    ]
    assert offenders == [], f"assign status via transition(), not directly: {offenders}"
