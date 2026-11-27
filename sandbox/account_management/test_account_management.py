from __future__ import annotations

import csv
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from io import StringIO
from typing import Callable

from account_management import (
    Account,
    AccountManager,
    AccountNotFoundError,
    AccountSnapshot,
    InsufficientFundsError,
    InsufficientSharesError,
    TransactionType,
    UnknownSymbolError,
    ValidationError,
    get_share_price,
    money,
    normalize_symbol,
    to_decimal,
)


def fixed_price_provider(prices: dict[str, Decimal]) -> Callable[[str], Decimal]:
    def provider(symbol: str) -> Decimal:
        normalized = symbol.strip().upper()
        if normalized not in prices:
            raise UnknownSymbolError(f"unsupported symbol: {symbol}")
        return prices[normalized]

    return provider


class FakeClock:
    def __init__(self, start: datetime) -> None:
        self._current = start

    def now(self) -> datetime:
        return self._current

    def advance_seconds(self, seconds: int) -> None:
        self._current += timedelta(seconds=seconds)


class AccountManagementTests(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = FakeClock(datetime(2024, 1, 1, 9, 0, 0, tzinfo=timezone.utc))
        self.price_provider = fixed_price_provider(
            {"AAPL": Decimal("150.00"), "TSLA": Decimal("250.00"), "GOOGL": Decimal("2800.00")}
        )

    def test_get_share_price_supported_symbols(self) -> None:
        self.assertEqual(get_share_price("AAPL"), Decimal("150.00"))
        self.assertEqual(get_share_price("TSLA"), Decimal("250.00"))
        self.assertEqual(get_share_price("GOOGL"), Decimal("2800.00"))
        self.assertEqual(get_share_price(" aapl "), Decimal("150.00"))

    def test_get_share_price_unknown_symbol_raises(self) -> None:
        with self.assertRaises(UnknownSymbolError):
            get_share_price("MSFT")

    def test_normalize_symbol_strips_uppercases_and_validates(self) -> None:
        self.assertEqual(normalize_symbol(" tsla "), "TSLA")
        with self.assertRaises(ValidationError):
            normalize_symbol(123)  # type: ignore[arg-type]
        with self.assertRaises(ValidationError):
            normalize_symbol("   ")
        with self.assertRaises(UnknownSymbolError):
            normalize_symbol("NFLX")

    def test_to_decimal_and_money_helpers(self) -> None:
        self.assertEqual(to_decimal(1.23), Decimal("1.23"))
        self.assertEqual(to_decimal("10.50"), Decimal("10.50"))
        self.assertEqual(money(Decimal("1.235")), Decimal("1.24"))
        with self.assertRaises(ValidationError):
            to_decimal("not-a-number", "amount")
        with self.assertRaises(ValidationError):
            to_decimal(Decimal("Infinity"), "amount")

    def test_create_account_with_initial_deposit(self) -> None:
        account = Account("ACC-1", "Alice", Decimal("1000"), clock=self.clock.now)
        self.assertEqual(account.account_id, "ACC-1")
        self.assertEqual(account.username, "Alice")
        self.assertEqual(account.cash_balance, Decimal("1000.00"))
        self.assertEqual(account.holdings, {})
        self.assertEqual(account.get_net_contributions(), Decimal("1000.00"))
        self.assertEqual(account.get_portfolio_value(), Decimal("1000.00"))
        self.assertEqual(account.transactions[0].type, TransactionType.CREATE_ACCOUNT)

    def test_create_account_rejects_negative_initial_deposit(self) -> None:
        with self.assertRaises(ValidationError):
            Account("ACC-1", "Alice", Decimal("-1"), clock=self.clock.now)

    def test_deposit_increases_cash_and_net_contributions(self) -> None:
        account = Account("ACC-1", "Alice", Decimal("1000"), clock=self.clock.now)
        account.deposit(Decimal("100"))
        self.assertEqual(account.cash_balance, Decimal("1100.00"))
        self.assertEqual(account.get_net_contributions(), Decimal("1100.00"))

    def test_withdraw_decreases_cash_and_net_contributions(self) -> None:
        account = Account("ACC-1", "Alice", Decimal("1000"), clock=self.clock.now)
        account.withdraw(Decimal("100"))
        self.assertEqual(account.cash_balance, Decimal("900.00"))
        self.assertEqual(account.get_net_contributions(), Decimal("900.00"))

    def test_deposit_rejects_non_positive_amount(self) -> None:
        account = Account("ACC-1", "Alice", Decimal("1000"), clock=self.clock.now)
        with self.assertRaises(ValidationError):
            account.deposit(Decimal("0"))
        with self.assertRaises(ValidationError):
            account.deposit(Decimal("-1"))

    def test_withdraw_rejects_non_positive_amount(self) -> None:
        account = Account("ACC-1", "Alice", Decimal("1000"), clock=self.clock.now)
        with self.assertRaises(ValidationError):
            account.withdraw(Decimal("0"))
        with self.assertRaises(ValidationError):
            account.withdraw(Decimal("-1"))

    def test_buy_rejects_invalid_quantity(self) -> None:
        account = Account("ACC-1", "Alice", Decimal("1000"), price_provider=self.price_provider, clock=self.clock.now)
        with self.assertRaises(ValidationError):
            account.buy("AAPL", 0)
        with self.assertRaises(ValidationError):
            account.buy("AAPL", -1)
        with self.assertRaises(ValidationError):
            account.buy("AAPL", 1.5)  # type: ignore[arg-type]

    def test_sell_rejects_invalid_quantity(self) -> None:
        account = Account("ACC-1", "Alice", Decimal("1000"), price_provider=self.price_provider, clock=self.clock.now)
        account.buy("AAPL", 1)
        with self.assertRaises(ValidationError):
            account.sell("AAPL", 0)
        with self.assertRaises(ValidationError):
            account.sell("AAPL", -1)
        with self.assertRaises(ValidationError):
            account.sell("AAPL", 1.5)  # type: ignore[arg-type]

    def test_buy_and_sell_holdings_updates(self) -> None:
        account = Account("ACC-1", "Alice", Decimal("1000"), price_provider=self.price_provider, clock=self.clock.now)
        account.buy("AAPL", 2)
        self.assertEqual(account.holdings, {"AAPL": 2})
        account.sell("AAPL", 1)
        self.assertEqual(account.holdings, {"AAPL": 1})

    def test_sell_all_shares_removes_symbol(self) -> None:
        account = Account("ACC-1", "Alice", Decimal("1000"), price_provider=self.price_provider, clock=self.clock.now)
        account.buy("AAPL", 1)
        account.sell("AAPL", 1)
        self.assertEqual(account.holdings, {})

    def test_invalid_operations_do_not_mutate(self) -> None:
        account = Account("ACC-1", "Alice", Decimal("100"), clock=self.clock.now)
        before = (account.cash_balance, account.holdings, account.transactions)
        with self.assertRaises(InsufficientFundsError):
            account.withdraw(Decimal("200"))
        with self.assertRaises(InsufficientFundsError):
            account.buy("AAPL", 1)
        with self.assertRaises(InsufficientSharesError):
            account.sell("AAPL", 1)
        self.assertEqual((account.cash_balance, account.holdings, account.transactions), before)

    def test_portfolio_value_is_cash_plus_holdings_value(self) -> None:
        account = Account("ACC-1", "Alice", Decimal("1000"), price_provider=self.price_provider, clock=self.clock.now)
        account.buy("AAPL", 2)
        self.assertEqual(account.get_holdings_value(), Decimal("300.00"))
        self.assertEqual(account.get_portfolio_value(), account.cash_balance + account.get_holdings_value())

    def test_profit_loss_with_unchanged_prices_is_zero(self) -> None:
        account = Account("ACC-1", "Alice", Decimal("1000"), price_provider=self.price_provider, clock=self.clock.now)
        account.buy("AAPL", 2)
        self.assertEqual(account.get_profit_loss(), Decimal("0.00"))

    def test_profit_loss_changes_when_price_provider_changes(self) -> None:
        prices = {"AAPL": Decimal("150.00")}
        account = Account("ACC-1", "Alice", Decimal("1000"), price_provider=fixed_price_provider(prices), clock=self.clock.now)
        account.buy("AAPL", 2)
        self.assertEqual(account.get_profit_loss(), Decimal("0.00"))
        prices["AAPL"] = Decimal("200.00")
        self.assertEqual(account.get_profit_loss(), Decimal("100.00"))

    def test_historical_queries_and_validation(self) -> None:
        account = Account("ACC-1", "Alice", Decimal("1000"), price_provider=self.price_provider, clock=self.clock.now)
        account.deposit(Decimal("100"))
        self.clock.advance_seconds(10)
        buy_aapl = account.buy("AAPL", 2)
        self.clock.advance_seconds(10)
        account.buy("TSLA", 1)
        self.clock.advance_seconds(10)
        sell_aapl = account.sell("AAPL", 1)

        self.assertEqual(account.get_holdings_at(transaction_id=sell_aapl.transaction_id), {"AAPL": 1, "TSLA": 1})
        self.assertEqual(account.get_cash_balance_at(transaction_id=sell_aapl.transaction_id), Decimal("700.00"))
        snapshot = account.get_snapshot_at(transaction_id=buy_aapl.transaction_id)
        self.assertIsInstance(snapshot, AccountSnapshot)
        self.assertEqual(snapshot.holdings, {"AAPL": 2})
        self.assertEqual(snapshot.cash_balance, Decimal("800.00"))
        with self.assertRaises(ValidationError):
            account.get_snapshot_at(as_of=buy_aapl.timestamp, transaction_id=buy_aapl.transaction_id)

    def test_list_transactions_filters_and_order(self) -> None:
        account = Account("ACC-1", "Alice", Decimal("1000"), price_provider=self.price_provider, clock=self.clock.now)
        account.deposit(Decimal("50"))
        self.clock.advance_seconds(10)
        buy_aapl = account.buy("AAPL", 1)
        self.clock.advance_seconds(10)
        account.buy("TSLA", 1)
        self.clock.advance_seconds(10)
        account.sell("AAPL", 1)

        self.assertEqual([tx.transaction_id for tx in account.list_transactions()], [1, 2, 3, 4, 5])
        self.assertEqual([tx.transaction_id for tx in account.list_transactions(transaction_type=TransactionType.BUY)], [3, 4])
        self.assertEqual([tx.transaction_id for tx in account.list_transactions(symbol="aapl")], [3, 5])
        self.assertEqual([tx.transaction_id for tx in account.list_transactions(transaction_type=TransactionType.BUY, symbol="AAPL")], [3])
        self.assertEqual([tx.transaction_id for tx in account.list_transactions(start=buy_aapl.timestamp, end=buy_aapl.timestamp)], [3])

    def test_account_manager_unique_ids_and_delegation(self) -> None:
        manager = AccountManager(price_provider=self.price_provider, clock=self.clock.now)
        a1 = manager.create_account("Alice", Decimal("1000"))
        a2 = manager.create_account("Bob", Decimal("500"))
        self.assertEqual(a1.account_id, "ACC-1")
        self.assertEqual(a2.account_id, "ACC-2")
        manager.deposit(a1.account_id, Decimal("100"))
        manager.withdraw(a1.account_id, Decimal("50"))
        manager.buy(a1.account_id, "AAPL", 1)
        manager.sell(a1.account_id, "AAPL", 1)
        self.assertEqual(manager.get_snapshot(a1.account_id).account_id, a1.account_id)
        self.assertEqual(manager.get_snapshot_at(a1.account_id, transaction_id=3).cash_balance, Decimal("1050.00"))
        self.assertEqual(manager.list_account_ids(), ["ACC-1", "ACC-2"])
        with self.assertRaises(AccountNotFoundError):
            manager.get_account("ACC-999")


class CsvExportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = FakeClock(datetime(2024, 1, 1, 9, 0, 0, tzinfo=timezone.utc))

    def _rows(self, csv_text: str) -> tuple[list[str] | None, list[dict[str, str]]]:
        reader = csv.DictReader(StringIO(csv_text))
        return reader.fieldnames, list(reader)

    def test_export_transactions_csv_includes_exact_header_chronological_rows_and_formats_values(self) -> None:
        account = Account("ACC-1", "Alice", Decimal("1000"), clock=self.clock.now)
        account.deposit(Decimal("100"))
        account.buy("AAPL", 2)
        account.sell("AAPL", 1)

        fieldnames, rows = self._rows(account.export_transactions_csv())

        self.assertEqual(fieldnames, ["ID", "Timestamp", "Type", "Symbol", "Quantity", "Price", "Amount", "Cash After"])
        self.assertEqual([row["ID"] for row in rows], ["1", "2", "3", "4"])
        self.assertEqual([row["Type"] for row in rows], ["CREATE_ACCOUNT", "DEPOSIT", "BUY", "SELL"])
        self.assertEqual([row["Timestamp"] for row in rows], [tx.timestamp.isoformat() for tx in account.transactions])

    def test_export_transactions_csv_filters_by_type_symbol_and_time(self) -> None:
        account = Account("ACC-1", "Alice", Decimal("1000"), clock=self.clock.now)
        account.deposit(Decimal("50"))
        self.clock.advance_seconds(10)
        buy_aapl = account.buy("AAPL", 1)
        self.clock.advance_seconds(10)
        account.buy("TSLA", 1)
        self.clock.advance_seconds(10)
        account.sell("AAPL", 1)

        _, buy_aapl_rows = self._rows(account.export_transactions_csv(transaction_type=TransactionType.BUY, symbol="aapl"))
        _, time_rows = self._rows(account.export_transactions_csv(start=buy_aapl.timestamp, end=buy_aapl.timestamp))

        self.assertEqual(len(buy_aapl_rows), 1)
        self.assertEqual(buy_aapl_rows[0]["ID"], str(buy_aapl.transaction_id))
        self.assertEqual([row["ID"] for row in time_rows], [str(buy_aapl.transaction_id)])

    def test_export_transactions_csv_rejects_unsupported_symbol_filter(self) -> None:
        account = Account("ACC-1", "Alice", Decimal("1000"), clock=self.clock.now)
        with self.assertRaises(UnknownSymbolError):
            account.export_transactions_csv(symbol="MSFT")

    def test_account_manager_export_transactions_csv_delegates_to_account_and_filters(self) -> None:
        manager = AccountManager(clock=self.clock.now)
        account = manager.create_account("Alice", Decimal("1000"))
        manager.deposit(account.account_id, Decimal("100"))
        manager.buy(account.account_id, "AAPL", 1)

        fieldnames, rows = self._rows(manager.export_transactions_csv(account.account_id, transaction_type=TransactionType.BUY))

        self.assertEqual(fieldnames, ["ID", "Timestamp", "Type", "Symbol", "Quantity", "Price", "Amount", "Cash After"])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["Type"], "BUY")
        self.assertEqual(rows[0]["Symbol"], "AAPL")

    def test_account_manager_export_transactions_csv_rejects_unknown_symbol(self) -> None:
        manager = AccountManager(clock=self.clock.now)
        account = manager.create_account("Alice", Decimal("1000"))
        with self.assertRaises(UnknownSymbolError):
            manager.export_transactions_csv(account.account_id, symbol="MSFT")


if __name__ == "__main__":
    unittest.main()
