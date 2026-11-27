from pathlib import Path

path = Path('test_account_management.py')
text = path.read_text()

if 'class CsvExportTests' not in text:
    insert = r'''

import csv
from io import StringIO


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
        self.assertEqual(rows[0]["Symbol"], "")
        self.assertEqual(rows[0]["Quantity"], "0")
        self.assertEqual(rows[0]["Price"], "")
        self.assertEqual(rows[0]["Amount"], "1000.00")
        self.assertEqual(rows[0]["Cash After"], "1000.00")
        self.assertEqual(rows[1]["Price"], "")
        self.assertEqual(rows[2]["Symbol"], "AAPL")
        self.assertEqual(rows[2]["Quantity"], "2")
        self.assertEqual(rows[2]["Price"], "150.00")
        self.assertEqual(rows[2]["Amount"], "300.00")
        self.assertEqual(rows[2]["Cash After"], "800.00")
        self.assertEqual(rows[3]["Quantity"], "1")
        self.assertEqual(rows[3]["Price"], "150.00")
        self.assertEqual(rows[3]["Amount"], "150.00")
        self.assertEqual(rows[3]["Cash After"], "950.00")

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
        self.assertEqual(buy_aapl_rows[0]["Type"], "BUY")
        self.assertEqual(buy_aapl_rows[0]["Symbol"], "AAPL")
        self.assertEqual(buy_aapl_rows[0]["Price"], "150.00")
        self.assertEqual(buy_aapl_rows[0]["Amount"], "150.00")
        self.assertEqual([row["ID"] for row in time_rows], [str(buy_aapl.transaction_id)])
        self.assertEqual(time_rows[0]["Timestamp"], buy_aapl.timestamp.isoformat())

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
        self.assertEqual(rows[0]["Price"], "150.00")

    def test_account_manager_export_transactions_csv_rejects_unknown_symbol(self) -> None:
        manager = AccountManager(clock=self.clock.now)
        account = manager.create_account("Alice", Decimal("1000"))

        with self.assertRaises(UnknownSymbolError):
            manager.export_transactions_csv(account.account_id, symbol="MSFT")
'''
    marker = '\n\nif __name__ == "__main__":\n    unittest.main()\n'
    if marker in text:
        text = text.replace(marker, insert + marker)
    else:
        text += insert
    path.write_text(text)
