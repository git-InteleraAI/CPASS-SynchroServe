"""Global pytest fixtures for backend test isolation.

Ensures tests that do not explicitly patch `app.services.min_wages.supabase`
never make real network requests to the external Supabase `min_wages` table.
Tests that explicitly patch `app.services.min_wages.supabase` override this
default mock within their own scope.
"""

from unittest.mock import MagicMock, patch
import pytest


@pytest.fixture(autouse=True)
def default_mock_min_wages_supabase():
    """Provide a deterministic mock for `app.services.min_wages.supabase`."""
    default_row = {
        "id": 1,
        "state": "ODISHA",
        "month": 1,
        "year": 2024,
        "effective_date": "2024-01-01",
        "skill_category": "SEMI-SKILLED",
        "minimum_wage": 12000.0,
        "source": "Test Fixture",
    }

    def table_mock(tbl_name):
        m = MagicMock()
        if tbl_name == "min_wages":
            chain = m.select.return_value.eq.return_value.eq.return_value.lte.return_value.order.return_value.limit.return_value
            chain.execute.return_value = MagicMock(data=[default_row])
        return m

    mock_sb = MagicMock()
    mock_sb.table.side_effect = table_mock

    with patch("app.services.min_wages.supabase", mock_sb):
        yield mock_sb
