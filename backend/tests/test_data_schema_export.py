"""Keep the checked-in field dictionary consistent with both supported SQL dialects."""
from pathlib import Path

from scripts.export_data_schema import render


def test_checked_in_database_dictionary_matches_models():
    document = Path(__file__).resolve().parents[2] / 'docs/DATABASE_SCHEMA.md'
    assert document.read_text(encoding='utf-8') == render(), 'Run python scripts/export_data_schema.py'
