from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from enum import Enum

SUPPORTED_SYMBOLS: tuple[str, ...] = ("AAPL", "TSLA", "GOOGL")
FIXED_SHARE_PRICES: dict[str, Decimal] = {
    "AAPL": Decimal("150.00"),
    "TSLA": Decimal("250.00"),
    "GOOGL": Decimal("2800.00"),
}


class AccountError(Exception):
    pass


class ValidationError(AccountError):
    pass


class AccountNotFoundError(AccountError):
    pass


class UnknownSymbolError(AccountError):
    pass


class InsufficientFundsError(AccountError):
    pass


class InsufficientSharesError(AccountError):
    pass


class TransactionType(str, Enum):
    CREATE_ACCOUNT = "CREATE_ACCOUNT"
    DEPOSIT = "DEPOSIT"
    WITHDRAW = "WITHDRAW"
    BUY = "BUY"
    SELL = "SELL"


@dataclass(frozen=True)
class Transaction:
    transaction_id: int
    account_id: str
    timestamp: datetime
    type: TransactionType
    amount: Decimal
    cash_balance_after: Decimal
    symbol: str | None = None
    quantity: int = 0
    price: Decimal | None = None


@dataclass(frozen=True)
class AccountSnapshot:
    account_id: str
    username: str
    as_of: datetime
    cash_balance: Decimal
    holdings: dict[str, int]
    holdings_value: Decimal
    total_value: Decimal
    net_contributions: Decimal
    profit_loss: Decimal
    profit_loss_percent: Decimal | None


@dataclass(frozen=True)
class AccountState:
    cash_balance: Decimal
    holdings: dict[str, int]
    net_contributions: Decimal
    as_of: datetime


def normalize_symbol(symbol: str) -> str:
    if not isinstance(symbol, str):
        raise ValidationError("symbol must be a string")
    normalized = symbol.strip().upper()
    if not normalized:
        raise ValidationError("symbol must be non-empty")
    if normalized not in SUPPORTED_SYMBOLS:
        raise UnknownSymbolError(f"unsupported symbol: {symbol}")
    return normalized


def get_share_price(symbol: str) -> Decimal:
    normalized = normalize_symbol(symbol)
    return money(FIXED_SHARE_PRICES[normalized])


def to_decimal(value, field_name: str = "value") -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValidationError(f"invalid {field_name}") from exc
    if not result.is_finite():
        raise ValidationError(f"invalid {field_name}")
    return result


def validate_positive_money(amount: Decimal, field_name: str = "amount") -> None:
    if amount <= 0:
        raise ValidationError(f"{field_name} must be greater than zero")


def validate_non_negative_money(amount: Decimal, field_name: str = "amount") -> None:
    if amount < 0:
        raise ValidationError(f"{field_name} must be zero or greater")


def validate_positive_quantity(quantity: int, field_name: str = "quantity") -> None:
    if isinstance(quantity, bool) or not isinstance(quantity, int):
        raise ValidationError(f"{field_name} must be a whole positive integer")
    if quantity <= 0:
        raise ValidationError(f"{field_name} must be greater than zero")


def money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def transactions_to_csv(transactions: list[Transaction]) -> str:
    """Return a CSV string for transaction rows with a header."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["ID", "Timestamp", "Type", "Symbol", "Quantity", "Price", "Amount", "Cash After"])
    for tx in transactions:
        timestamp = tx.timestamp.astimezone(timezone.utc).isoformat() if tx.timestamp.tzinfo is not None else tx.timestamp.isoformat()
        writer.writerow([
            tx.transaction_id,
            timestamp,
            tx.type.value,
            tx.symbol or "",
            tx.quantity,
            "" if tx.price is None else f"{money(tx.price):f}",
            f"{money(tx.amount):f}",
            f"{money(tx.cash_balance_after):f}",
        ])
    return buffer.getvalue()


class Account:
    def __init__(self, account_id, username, initial_deposit=Decimal("0"), price_provider=get_share_price, clock=None):
        if not isinstance(account_id, str) or not account_id.strip():
            raise ValidationError("account_id must be non-empty")
        if not isinstance(username, str) or not username.strip():
            raise ValidationError("username must be non-empty")
        deposit = to_decimal(initial_deposit, "initial_deposit")
        validate_non_negative_money(deposit, "initial_deposit")
        self._account_id = account_id.strip()
        self._username = username.strip()
        self._price_provider = price_provider
        self._clock = clock
        self._cash_balance = money(deposit)
        self._holdings: dict[str, int] = {}
        self._net_contributions = money(deposit)
        self._transactions: list[Transaction] = []
        if deposit > 0:
            self._record_transaction(TransactionType.CREATE_ACCOUNT, amount=deposit, cash_balance_after=self._cash_balance)

    @property
    def account_id(self):
        return self._account_id

    @property
    def username(self):
        return self._username

    @property
    def cash_balance(self):
        return self._cash_balance

    @property
    def holdings(self):
        return dict(self._holdings)

    @property
    def transactions(self):
        return list(self._transactions)

    def _now(self):
        now = self._clock() if self._clock is not None else datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        return now.astimezone(timezone.utc)

    def _next_transaction_id(self):
        return len(self._transactions) + 1

    def _record_transaction(self, transaction_type, amount, cash_balance_after, symbol=None, quantity=0, price=None):
        tx = Transaction(
            transaction_id=self._next_transaction_id(),
            account_id=self._account_id,
            timestamp=self._now(),
            type=transaction_type,
            amount=money(amount),
            cash_balance_after=money(cash_balance_after),
            symbol=symbol,
            quantity=quantity,
            price=money(price) if price is not None else None,
        )
        self._transactions.append(tx)
        return tx

    def _validate_historical_args(self, as_of, transaction_id):
        if as_of is not None and transaction_id is not None:
            raise ValidationError("provide either as_of or transaction_id, not both")
        if as_of is not None and as_of.tzinfo is None:
            raise ValidationError("as_of must be timezone-aware")
        if transaction_id is not None and (isinstance(transaction_id, bool) or not isinstance(transaction_id, int) or transaction_id < 1):
            raise ValidationError("transaction_id must be a positive integer")

    def deposit(self, amount):
        amt = money(to_decimal(amount, "amount"))
        validate_positive_money(amt, "amount")
        self._cash_balance = money(self._cash_balance + amt)
        self._net_contributions = money(self._net_contributions + amt)
        return self._record_transaction(TransactionType.DEPOSIT, amt, self._cash_balance)

    def withdraw(self, amount):
        amt = money(to_decimal(amount, "amount"))
        validate_positive_money(amt, "amount")
        if amt > self._cash_balance:
            raise InsufficientFundsError("insufficient cash balance")
        self._cash_balance = money(self._cash_balance - amt)
        self._net_contributions = money(self._net_contributions - amt)
        return self._record_transaction(TransactionType.WITHDRAW, amt, self._cash_balance)

    def buy(self, symbol, quantity):
        normalized = normalize_symbol(symbol)
        validate_positive_quantity(quantity, "quantity")
        price = money(to_decimal(self._price_provider(normalized), "price"))
        total_cost = money(price * quantity)
        if total_cost > self._cash_balance:
            raise InsufficientFundsError("insufficient cash balance")
        self._cash_balance = money(self._cash_balance - total_cost)
        self._holdings[normalized] = self._holdings.get(normalized, 0) + quantity
        return self._record_transaction(TransactionType.BUY, total_cost, self._cash_balance, normalized, quantity, price)

    def sell(self, symbol, quantity):
        normalized = normalize_symbol(symbol)
        validate_positive_quantity(quantity, "quantity")
        held = self._holdings.get(normalized, 0)
        if held < quantity:
            raise InsufficientSharesError("insufficient shares held")
        price = money(to_decimal(self._price_provider(normalized), "price"))
        total_value = money(price * quantity)
        self._cash_balance = money(self._cash_balance + total_value)
        remaining = held - quantity
        if remaining:
            self._holdings[normalized] = remaining
        else:
            self._holdings.pop(normalized, None)
        return self._record_transaction(TransactionType.SELL, total_value, self._cash_balance, normalized, quantity, price)

    def get_cash_balance(self):
        return self.cash_balance

    def get_holdings(self):
        return dict(self._holdings)

    def get_holdings_value(self):
        total = Decimal("0")
        for symbol, qty in self._holdings.items():
            total += money(self._price_provider(symbol)) * qty
        return money(total)

    def get_portfolio_value(self):
        return money(self._cash_balance + self.get_holdings_value())

    def get_net_contributions(self):
        return self._net_contributions

    def get_profit_loss(self):
        return money(self.get_portfolio_value() - self._net_contributions)

    def get_profit_loss_percent(self):
        if self._net_contributions == 0:
            return None
        return money((self.get_profit_loss() / self._net_contributions) * Decimal("100"))

    def get_snapshot(self):
        return AccountSnapshot(
            account_id=self._account_id,
            username=self._username,
            as_of=self._now(),
            cash_balance=self.get_cash_balance(),
            holdings=self.get_holdings(),
            holdings_value=self.get_holdings_value(),
            total_value=self.get_portfolio_value(),
            net_contributions=self.get_net_contributions(),
            profit_loss=self.get_profit_loss(),
            profit_loss_percent=self.get_profit_loss_percent(),
        )

    def _replay_to(self, cutoff=None, as_of=None):
        cash = Decimal("0")
        holdings = {}
        net = Decimal("0")
        last_ts = self._now()
        for tx in self._transactions:
            if cutoff is not None and tx.transaction_id > cutoff:
                break
            if as_of is not None and tx.timestamp > as_of:
                break
            last_ts = tx.timestamp
            if tx.type in (TransactionType.CREATE_ACCOUNT, TransactionType.DEPOSIT):
                cash += tx.amount
                net += tx.amount
            elif tx.type == TransactionType.WITHDRAW:
                cash -= tx.amount
                net -= tx.amount
            elif tx.type == TransactionType.BUY:
                cash -= tx.amount
                holdings[tx.symbol or ""] = holdings.get(tx.symbol or "", 0) + tx.quantity
            elif tx.type == TransactionType.SELL:
                cash += tx.amount
                symbol = tx.symbol or ""
                remaining = holdings.get(symbol, 0) - tx.quantity
                if remaining:
                    holdings[symbol] = remaining
                else:
                    holdings.pop(symbol, None)
        return AccountState(money(cash), dict(holdings), money(net), last_ts)

    def get_state_at(self, as_of=None, transaction_id=None):
        self._validate_historical_args(as_of, transaction_id)
        if transaction_id is not None:
            return self._replay_to(cutoff=transaction_id)
        if as_of is not None:
            return self._replay_to(as_of=as_of)
        return self._replay_to(cutoff=len(self._transactions))

    def get_holdings_at(self, as_of=None, transaction_id=None):
        return dict(self.get_state_at(as_of=as_of, transaction_id=transaction_id).holdings)

    def get_cash_balance_at(self, as_of=None, transaction_id=None):
        return self.get_state_at(as_of=as_of, transaction_id=transaction_id).cash_balance

    def get_holdings_value_at(self, as_of=None, transaction_id=None):
        state = self.get_state_at(as_of=as_of, transaction_id=transaction_id)
        total = Decimal("0")
        for symbol, qty in state.holdings.items():
            total += money(self._price_provider(symbol)) * qty
        return money(total)

    def get_portfolio_value_at(self, as_of=None, transaction_id=None):
        state = self.get_state_at(as_of=as_of, transaction_id=transaction_id)
        return money(state.cash_balance + self.get_holdings_value_at(as_of=as_of, transaction_id=transaction_id))

    def get_profit_loss_at(self, as_of=None, transaction_id=None):
        state = self.get_state_at(as_of=as_of, transaction_id=transaction_id)
        return money(self.get_portfolio_value_at(as_of=as_of, transaction_id=transaction_id) - state.net_contributions)

    def get_snapshot_at(self, as_of=None, transaction_id=None):
        state = self.get_state_at(as_of=as_of, transaction_id=transaction_id)
        holdings_value = self.get_holdings_value_at(as_of=as_of, transaction_id=transaction_id)
        total_value = money(state.cash_balance + holdings_value)
        profit_loss = money(total_value - state.net_contributions)
        percent = None if state.net_contributions == 0 else money((profit_loss / state.net_contributions) * Decimal("100"))
        return AccountSnapshot(
            account_id=self._account_id,
            username=self._username,
            as_of=state.as_of,
            cash_balance=state.cash_balance,
            holdings=dict(state.holdings),
            holdings_value=holdings_value,
            total_value=total_value,
            net_contributions=state.net_contributions,
            profit_loss=profit_loss,
            profit_loss_percent=percent,
        )

    def list_transactions(self, transaction_type=None, symbol=None, start=None, end=None):
        if symbol is not None:
            symbol = normalize_symbol(symbol)
        result = []
        for tx in self._transactions:
            if transaction_type is not None and tx.type != transaction_type:
                continue
            if symbol is not None and tx.symbol != symbol:
                continue
            if start is not None and tx.timestamp < start:
                continue
            if end is not None and tx.timestamp > end:
                continue
            result.append(tx)
        return list(result)

    def export_transactions_csv(self, transaction_type: TransactionType | None = None, symbol: str | None = None, start: datetime | None = None, end: datetime | None = None) -> str:
        return transactions_to_csv(self.list_transactions(transaction_type=transaction_type, symbol=symbol, start=start, end=end))


class AccountManager:
    def __init__(self, price_provider=get_share_price, clock=None):
        self._price_provider = price_provider
        self._clock = clock
        self._accounts: dict[str, Account] = {}
        self._next_id = 1

    def _generate_account_id(self):
        account_id = f"ACC-{self._next_id}"
        self._next_id += 1
        return account_id

    def create_account(self, username, initial_deposit=Decimal("0")):
        account = Account(self._generate_account_id(), username, initial_deposit, self._price_provider, self._clock)
        self._accounts[account.account_id] = account
        return account

    def get_account(self, account_id):
        try:
            return self._accounts[account_id]
        except KeyError as exc:
            raise AccountNotFoundError(f"account not found: {account_id}") from exc

    def list_accounts(self):
        return list(self._accounts.values())

    def list_account_ids(self):
        return list(self._accounts.keys())

    def deposit(self, account_id, amount):
        return self.get_account(account_id).deposit(amount)

    def withdraw(self, account_id, amount):
        return self.get_account(account_id).withdraw(amount)

    def buy(self, account_id, symbol, quantity):
        return self.get_account(account_id).buy(symbol, quantity)

    def sell(self, account_id, symbol, quantity):
        return self.get_account(account_id).sell(symbol, quantity)

    def get_snapshot(self, account_id):
        return self.get_account(account_id).get_snapshot()

    def get_snapshot_at(self, account_id, as_of=None, transaction_id=None):
        return self.get_account(account_id).get_snapshot_at(as_of=as_of, transaction_id=transaction_id)

    def list_transactions(self, account_id, transaction_type=None, symbol=None, start=None, end=None):
        return self.get_account(account_id).list_transactions(transaction_type=transaction_type, symbol=symbol, start=start, end=end)

    def export_transactions_csv(self, account_id: str, transaction_type: TransactionType | None = None, symbol: str | None = None, start: datetime | None = None, end: datetime | None = None) -> str:
        return self.get_account(account_id).export_transactions_csv(transaction_type=transaction_type, symbol=symbol, start=start, end=end)
