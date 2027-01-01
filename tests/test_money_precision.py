import sys
from decimal import Decimal

import pytest

from app.governance import budgets, users
from app.governance.pricing_defaults import PRICES
from scripts import manage


def test_fallback_rates_are_decimal_pairs():
    assert PRICES
    for input_rate, output_rate in PRICES.values():
        assert isinstance(input_rate, Decimal)
        assert isinstance(output_rate, Decimal)


def test_cli_preserves_budget_and_zero_removes_it(monkeypatch):
    users.create_department("Eng")
    amount = "123456.123456789123"
    monkeypatch.setattr(sys, "argv", ["manage.py", "set-budget", "Eng", amount])
    assert manage.main() == 0
    assert budgets.budget_status("Eng")["limit"] == Decimal(amount)
    monkeypatch.setattr(sys, "argv", ["manage.py", "set-budget", "Eng", "0"])
    assert manage.main() == 0
    assert budgets.budget_status("Eng")["limit"] is None


def test_cli_displays_four_places(monkeypatch, capsys):
    users.create_department("Eng")
    monkeypatch.setattr(sys, "argv", ["manage.py", "set-budget", "Eng", "1.23456"])
    assert manage.main() == 0
    assert "$1.2346" in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", ["manage.py", "budgets"])
    assert manage.main() == 0
    assert "$0.0000 / $1.2346" in capsys.readouterr().out


@pytest.mark.parametrize("amount", ["bad", "NaN", "sNaN", "Infinity"])
def test_cli_rejects_invalid_budget(monkeypatch, capsys, amount):
    monkeypatch.setattr(sys, "argv", ["manage.py", "set-budget", "Eng", amount])
    with pytest.raises(SystemExit) as error:
        manage.main()
    assert error.value.code != 0
    assert "finite" in capsys.readouterr().err
