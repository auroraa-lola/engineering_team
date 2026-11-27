# Design: Trading Simulation Account Management System

## 1. Overview

Build a simple in-memory account management system for a trading simulation platform.

The system supports:

- Creating user accounts with an optional initial deposit.
- Depositing and withdrawing cash.
- Buying and selling shares by symbol and quantity.
- Preventing invalid operations:
  - Withdrawals that exceed cash balance.
  - Purchases that exceed available cash.
  - Sales that exceed current holdings.
- Reporting:
  - Current and historical holdings.
  - Current and historical portfolio value.
  - Current and historical profit/loss.
  - Full transaction history.
- Fixed test share prices via `get_share_price(symbol)` for:
  - `AAPL`
  - `TSLA`
  - `GOOGL`

All files live in the same directory. No packages or subdirectories.

Use only Python standard library plus `gradio`, already installed in the uv project.

---

## 2. File Layout

The team should create the following files in the project root:

```text
account_management.py
app.py
_validate.py
test_account_management.py
```

Ownership:

| File | Owner |
|---|---|
| `account_management.py` | `backend_engineer` |
| `app.py` | `frontend_engineer` |
| `_validate.py` | `frontend_engineer` |
| `test_account_management.py` | `test_engineer` |

---

## 3. Backend Design: `account_management.py`

### 3.1 Backend Goals

The backend should be UI-independent and fully unit-testable.

It should expose:

- Domain models for accounts, transactions, and snapshots.
- A fixed-price test implementation of `get_share_price(symbol)`.
- An `Account` class for account-level operations.
- An `AccountManager` class for managing multiple accounts.
- Clear exceptions for invalid operations.

Use `Decimal` from the Python standard library for money and prices. Do not use `float` internally for financial state.

Quantities are whole shares and should be represented as positive integers.

---

## 3.2 Constants

```python
SUPPORTED_SYMBOLS: tuple[str, ...]
```

Expected symbols:

```text
AAPL
TSLA
GOOGL
```

```python
FIXED_SHARE_PRICES: dict[str, Decimal]
```

Recommended fixed prices:

```text
AAPL  = Decimal("150.00")
TSLA  = Decimal("250.00")
GOOGL = Decimal("2800.00")
```

---

## 3.3 Exceptions

All domain-specific exceptions should inherit from `AccountError`.

```python
class AccountError(Exception):
    """Base exception for account management errors."""
```

```python
class ValidationError(AccountError):
    """Raised when input data is invalid."""
```

```python
class AccountNotFoundError(AccountError):
    """Raised when an account id is not found."""
```

```python
class UnknownSymbolError(AccountError):
    """Raised when an unsupported symbol is requested."""
```

```python
class InsufficientFundsError(AccountError):
    """Raised when cash balance is too low for withdraw or buy."""
```

```python
class InsufficientSharesError(AccountError):
    """Raised when attempting to sell more shares than held."""
```

---

## 3.4 Price Function

The backend must provide the required fixed-price implementation.

```python
def get_share_price(symbol: str) -> Decimal:
    """Return the current fixed share price for a supported symbol."""
```

Behavior:

- Normalize `symbol` by stripping whitespace and uppercasing.
- Return a `Decimal`.
- Raise `UnknownSymbolError` for unsupported symbols.

---

## 3.5 Helper Functions

```python
def normalize_symbol(symbol: str) -> str:
    """Normalize and validate a share symbol."""
```

```python
def to_decimal(value: Decimal | int | float | str, field_name: str = "value") -> Decimal:
    """Convert a numeric input into Decimal for internal financial use."""
```

Rules:

- Convert through `str(value)` for floats to avoid binary float surprises.
- Raise `ValidationError` if conversion fails.

```python
def validate_positive_money(amount: Decimal, field_name: str = "amount") -> None:
    """Validate that a money amount is greater than zero."""
```

```python
def validate_non_negative_money(amount: Decimal, field_name: str = "amount") -> None:
    """Validate that a money amount is zero or greater."""
```

```python
def validate_positive_quantity(quantity: int, field_name: str = "quantity") -> None:
    """Validate that a quantity is a positive whole number."""
```

```python
def money(value: Decimal) -> Decimal:
    """Normalize a Decimal money value to cents."""
```

Recommended behavior:

- Quantize to two decimal places using standard rounding.
- Return a `Decimal`.

---

## 3.6 Transaction Types

Use string constants or an enum. Prefer an enum from the standard library.

```python
class TransactionType(str, Enum):
    CREATE_ACCOUNT = "CREATE_ACCOUNT"
    DEPOSIT = "DEPOSIT"
    WITHDRAW = "WITHDRAW"
    BUY = "BUY"
    SELL = "SELL"
```

---

## 3.7 Data Model: `Transaction`

Use `@dataclass(frozen=True)`.

```python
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
```

Field meanings:

| Field | Meaning |
|---|---|
| `transaction_id` | Monotonically increasing account-local transaction id. First transaction should be `1`. |
| `account_id` | Owning account id. |
| `timestamp` | UTC timestamp. |
| `type` | Transaction type. |
| `amount` | Cash impact or trade notional. Deposits positive, withdrawals positive, buys/sells trade value positive. |
| `cash_balance_after` | Cash balance immediately after the transaction. |
| `symbol` | Share symbol for trade transactions, otherwise `None`. |
| `quantity` | Share quantity for trade transactions, otherwise `0`. |
| `price` | Per-share execution price for trade transactions, otherwise `None`. |

Notes:

- For `BUY`, `amount = price * quantity`.
- For `SELL`, `amount = price * quantity`.
- Store prices at execution time for historical transaction display.
- Historical portfolio valuation should use the current injected price provider unless otherwise specified.

---

## 3.8 Data Model: `AccountSnapshot`

Use `@dataclass(frozen=True)`.

```python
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
```

Field meanings:

| Field | Meaning |
|---|---|
| `cash_balance` | Available cash as of the snapshot point. |
| `holdings` | Non-zero share quantities by symbol. |
| `holdings_value` | Current value of holdings using current share prices. |
| `total_value` | `cash_balance + holdings_value`. |
| `net_contributions` | Deposits minus withdrawals as of the snapshot point. |
| `profit_loss` | `total_value - net_contributions`. |
| `profit_loss_percent` | `profit_loss / net_contributions * 100`, or `None` when net contributions are zero. |

Important interpretation:

- Because users can deposit and withdraw after account creation, profit/loss should be measured against net external cash contributions, not raw cash balance.
- Initial deposit is treated as the first contribution.
- Deposits increase `net_contributions`.
- Withdrawals decrease `net_contributions`.
- Buys and sells do not change `net_contributions`.

---

## 3.9 Internal Historical State Model

Use a private dataclass for replaying state.

```python
@dataclass(frozen=True)
class AccountState:
    cash_balance: Decimal
    holdings: dict[str, int]
    net_contributions: Decimal
    as_of: datetime
```

This can be internal to the backend module.

---

## 3.10 Class: `Account`

```python
class Account:
    def __init__(
        self,
        account_id: str,
        username: str,
        initial_deposit: Decimal | int | float | str = Decimal("0"),
        price_provider: Callable[[str], Decimal] = get_share_price,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        ...
```

Constructor behavior:

- Validate `account_id` is non-empty.
- Validate `username` is non-empty.
- Validate `initial_deposit >= 0`.
- Initialize cash balance to `initial_deposit`.
- Initialize empty holdings.
- Initialize empty transaction list.
- If `initial_deposit > 0`, record a `CREATE_ACCOUNT` transaction with `amount = initial_deposit`.
- If `initial_deposit == 0`, still create the account but no contribution transaction is required. Backend may choose to record a zero-value `CREATE_ACCOUNT` transaction, but tests and UI should not depend on that.

Recommended `clock` behavior:

- If `clock` is `None`, use current UTC datetime.
- Injecting a clock helps deterministic tests.

### Public Properties

```python
@property
def account_id(self) -> str:
    ...
```

```python
@property
def username(self) -> str:
    ...
```

```python
@property
def cash_balance(self) -> Decimal:
    ...
```

```python
@property
def holdings(self) -> dict[str, int]:
    ...
```

Returns a copy, not the internal mutable dictionary.

```python
@property
def transactions(self) -> list[Transaction]:
    ...
```

Returns a copy, not the internal mutable list.

---

### Account Cash Operations

```python
def deposit(self, amount: Decimal | int | float | str) -> Transaction:
    """Deposit funds into the account."""
```

Rules:

- `amount > 0`.
- Increase cash balance.
- Increase net contributions.
- Record `DEPOSIT`.
- Return the created transaction.

```python
def withdraw(self, amount: Decimal | int | float | str) -> Transaction:
    """Withdraw funds from available cash."""
```

Rules:

- `amount > 0`.
- Reject if `amount > cash_balance`.
- Decrease cash balance.
- Decrease net contributions.
- Record `WITHDRAW`.
- Return the created transaction.
- Raise `InsufficientFundsError` if the withdrawal would make cash negative.

---

### Account Trade Operations

```python
def buy(self, symbol: str, quantity: int) -> Transaction:
    """Buy shares at the current share price."""
```

Rules:

- Normalize and validate symbol.
- Validate `quantity > 0`.
- Get current price from `price_provider`.
- Calculate `total_cost = price * quantity`.
- Reject if `total_cost > cash_balance`.
- Decrease cash balance by total cost.
- Increase holding quantity for symbol.
- Record `BUY`.
- Return the created transaction.
- Raise `InsufficientFundsError` if cash is insufficient.

```python
def sell(self, symbol: str, quantity: int) -> Transaction:
    """Sell shares at the current share price."""
```

Rules:

- Normalize and validate symbol.
- Validate `quantity > 0`.
- Reject if current holding for symbol is less than quantity.
- Get current price from `price_provider`.
- Calculate `total_value = price * quantity`.
- Increase cash balance by total value.
- Decrease holding quantity.
- Remove symbol from holdings if quantity becomes zero.
- Record `SELL`.
- Return the created transaction.
- Raise `InsufficientSharesError` if holdings are insufficient.

---

### Current Reporting Methods

```python
def get_cash_balance(self) -> Decimal:
    """Return current cash balance."""
```

```python
def get_holdings(self) -> dict[str, int]:
    """Return current non-zero holdings."""
```

```python
def get_holdings_value(self) -> Decimal:
    """Return current market value of all holdings."""
```

```python
def get_portfolio_value(self) -> Decimal:
    """Return current total account value: cash plus holdings value."""
```

```python
def get_net_contributions(self) -> Decimal:
    """Return current deposits minus withdrawals."""
```

```python
def get_profit_loss(self) -> Decimal:
    """Return current profit/loss relative to net contributions."""
```

```python
def get_profit_loss_percent(self) -> Decimal | None:
    """Return current profit/loss percentage, or None when net contributions are zero."""
```

```python
def get_snapshot(self) -> AccountSnapshot:
    """Return a current account snapshot."""
```

---

### Historical Reporting Methods

Historical queries should support either:

- `as_of`: include transactions with `timestamp <= as_of`
- `transaction_id`: include transactions with `transaction_id <= transaction_id`

If both are provided, raise `ValidationError`.

```python
def get_state_at(
    self,
    as_of: datetime | None = None,
    transaction_id: int | None = None,
) -> AccountState:
    """Replay transactions and return account state at a point in time."""
```

```python
def get_holdings_at(
    self,
    as_of: datetime | None = None,
    transaction_id: int | None = None,
) -> dict[str, int]:
    """Return holdings at a point in time."""
```

```python
def get_cash_balance_at(
    self,
    as_of: datetime | None = None,
    transaction_id: int | None = None,
) -> Decimal:
    """Return cash balance at a point in time."""
```

```python
def get_holdings_value_at(
    self,
    as_of: datetime | None = None,
    transaction_id: int | None = None,
) -> Decimal:
    """Return holdings value at a point in time using current prices."""
```

```python
def get_portfolio_value_at(
    self,
    as_of: datetime | None = None,
    transaction_id: int | None = None,
) -> Decimal:
    """Return total account value at a point in time using current prices."""
```

```python
def get_profit_loss_at(
    self,
    as_of: datetime | None = None,
    transaction_id: int | None = None,
) -> Decimal:
    """Return profit/loss at a point in time."""
```

```python
def get_snapshot_at(
    self,
    as_of: datetime | None = None,
    transaction_id: int | None = None,
) -> AccountSnapshot:
    """Return an account snapshot at a point in time."""
```

Historical replay rules:

- Start from zero cash, empty holdings, zero net contributions.
- Apply each transaction up to the cutoff.
- For deposits and account creation, increase cash and net contributions.
- For withdrawals, decrease cash and net contributions.
- For buys, decrease cash and increase holdings using recorded `amount`, `symbol`, and `quantity`.
- For sells, increase cash and decrease holdings using recorded `amount`, `symbol`, and `quantity`.

---

### Transaction Listing

```python
def list_transactions(
    self,
    transaction_type: TransactionType | None = None,
    symbol: str | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
) -> list[Transaction]:
    """List transactions over time with optional filters."""
```

Behavior:

- Return transactions ordered by `transaction_id` ascending.
- If `transaction_type` is supplied, filter by type.
- If `symbol` is supplied, normalize it and filter by symbol.
- If `start` is supplied, include transactions with `timestamp >= start`.
- If `end` is supplied, include transactions with `timestamp <= end`.

---

### Private Account Helpers

These should be implemented but are internal.

```python
def _next_transaction_id(self) -> int:
    ...
```

```python
def _now(self) -> datetime:
    ...
```

```python
def _record_transaction(
    self,
    transaction_type: TransactionType,
    amount: Decimal,
    cash_balance_after: Decimal,
    symbol: str | None = None,
    quantity: int = 0,
    price: Decimal | None = None,
) -> Transaction:
    ...
```

```python
def _validate_historical_args(
    self,
    as_of: datetime | None,
    transaction_id: int | None,
) -> None:
    ...
```

---

## 3.11 Class: `AccountManager`

The UI should use this instead of directly managing accounts.

```python
class AccountManager:
    def __init__(
        self,
        price_provider: Callable[[str], Decimal] = get_share_price,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        ...
```

### Account Management

```python
def create_account(
    self,
    username: str,
    initial_deposit: Decimal | int | float | str = Decimal("0"),
) -> Account:
    """Create and store a new account."""
```

Rules:

- Generate unique account ids.
- Recommended format: `ACC-1`, `ACC-2`, etc.
- Return the created account.

```python
def get_account(self, account_id: str) -> Account:
    """Return account by id or raise AccountNotFoundError."""
```

```python
def list_accounts(self) -> list[Account]:
    """Return all accounts."""
```

```python
def list_account_ids(self) -> list[str]:
    """Return all account ids."""
```

### Delegated Account Operations

```python
def deposit(
    self,
    account_id: str,
    amount: Decimal | int | float | str,
) -> Transaction:
    ...
```

```python
def withdraw(
    self,
    account_id: str,
    amount: Decimal | int | float | str,
) -> Transaction:
    ...
```

```python
def buy(
    self,
    account_id: str,
    symbol: str,
    quantity: int,
) -> Transaction:
    ...
```

```python
def sell(
    self,
    account_id: str,
    symbol: str,
    quantity: int,
) -> Transaction:
    ...
```

### Delegated Reporting

```python
def get_snapshot(self, account_id: str) -> AccountSnapshot:
    ...
```

```python
def get_snapshot_at(
    self,
    account_id: str,
    as_of: datetime | None = None,
    transaction_id: int | None = None,
) -> AccountSnapshot:
    ...
```

```python
def list_transactions(
    self,
    account_id: str,
    transaction_type: TransactionType | None = None,
    symbol: str | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
) -> list[Transaction]:
    ...
```

---

## 4. Frontend Design: `app.py`

### 4.1 Frontend Goals

Build a simple Gradio app that lets a user:

- Create an account.
- Deposit funds.
- Withdraw funds.
- Buy shares.
- Sell shares.
- View current or historical account report.
- View transaction history.

The frontend should not contain business rules beyond basic input conversion. All domain validation should happen in `account_management.py`.

---

## 4.2 Gradio 6 API Guidance

Use current Gradio 6 Blocks APIs.

Import:

```python
import gradio as gr
```

Build the UI with:

```python
with gr.Blocks(title="Trading Simulation Account Manager") as demo:
    ...
```

Expose:

```python
def create_app() -> gr.Blocks:
    ...
```

Run the app only under:

```python
if __name__ == "__main__":
    create_app().launch()
```

Important Gradio 6 guidance for the frontend engineer:

- Use `gr.Blocks`, not the older high-level `Interface` pattern.
- Use event listeners with keyword arguments:

```python
button.click(
    fn=handler_function,
    inputs=[component_1, component_2],
    outputs=[component_3, component_4],
)
```

- `inputs` and `outputs` should be component objects or lists of component objects.
- Use `gr.State(value=...)` for per-session backend state.
- Return the updated state object to a `gr.State` output after mutating the account manager.
- Avoid deprecated `.style()` calls.
- Avoid relying on dynamic component updates for this app. Prefer a text box for account id instead of a dynamically updated dropdown.
- Avoid `gr.update()` unless absolutely necessary. This design does not require it.
- Use simple stable component kwargs:
  - `gr.Textbox(label=..., placeholder=..., value=..., lines=..., interactive=...)`
  - `gr.Number(label=..., value=..., precision=..., interactive=...)`
  - `gr.Dropdown(label=..., choices=..., value=..., interactive=...)`
  - `gr.Button(value=...)`
  - `gr.Markdown(value=...)`
  - `gr.Dataframe(label=..., headers=..., value=..., interactive=False)`
  - `gr.JSON(label=..., value=...)`
  - `gr.State(value=...)`
- Use layout containers:
  - `with gr.Row():`
  - `with gr.Column():`
  - `with gr.Tab("Tab Name"):`
  - `with gr.Accordion("Title", open=False):`
- `_validate.py` should construct the app but must not launch it.

---

## 4.3 Frontend Module Functions

### App Construction

```python
def create_app() -> gr.Blocks:
    """Construct and return the Gradio Blocks app."""
```

---

### Input Conversion Helpers

```python
def parse_optional_transaction_id(value: float | int | None) -> int | None:
    """Convert a Gradio Number value into an optional transaction id."""
```

Behavior:

- `None` means current state.
- Empty/invalid values should return `None` or raise a user-facing `ValueError`.
- Convert through `int(value)`.
- Reject values less than 1.

```python
def parse_quantity(value: float | int | None) -> int:
    """Convert a Gradio Number value into a positive integer quantity."""
```

```python
def stringify_error(error: Exception) -> str:
    """Format backend exceptions for display in the UI."""
```

---

### Formatting Helpers

```python
def format_money(value: Decimal) -> str:
    """Format Decimal money for display."""
```

Example output:

```text
$1,234.56
```

```python
def format_percent(value: Decimal | None) -> str:
    """Format percentage or N/A."""
```

```python
def snapshot_to_markdown(snapshot: AccountSnapshot) -> str:
    """Convert an account snapshot into Markdown summary text."""
```

Recommended markdown content:

```text
### Account Summary

Account: ACC-1
User: Alice
Cash Balance: $700.00
Holdings Value: $300.00
Total Portfolio Value: $1,000.00
Net Contributions: $1,000.00
Profit/Loss: $0.00
Profit/Loss %: 0.00%
```

```python
def snapshot_to_json(snapshot: AccountSnapshot) -> dict[str, object]:
    """Convert snapshot to JSON-serializable dict."""
```

```python
def holdings_to_rows(snapshot: AccountSnapshot) -> list[list[object]]:
    """Convert holdings into dataframe rows."""
```

Recommended dataframe columns:

```text
Symbol
Quantity
Current Price
Market Value
```

```python
def transactions_to_rows(transactions: list[Transaction]) -> list[list[object]]:
    """Convert transactions into dataframe rows."""
```

Recommended dataframe columns:

```text
ID
Timestamp
Type
Symbol
Quantity
Price
Amount
Cash After
```

---

## 4.4 Frontend Event Handlers

All handlers should catch `AccountError`, `ValueError`, and general `Exception` to prevent the UI from crashing. Display user-friendly messages in status markdown/text.

### Create Account Handler

```python
def handle_create_account(
    manager: AccountManager,
    username: str,
    initial_deposit: float | int | None,
) -> tuple[AccountManager, str, str, str, list[list[object]], list[list[object]], dict[str, object]]:
    ...
```

Inputs:

- `manager_state`
- `username_textbox`
- `initial_deposit_number`

Outputs:

- `manager_state`
- active account id textbox
- status markdown/text
- summary markdown
- holdings dataframe
- transactions dataframe
- snapshot JSON

Behavior:

- Create account through `manager.create_account`.
- Set active account id to the new account id.
- Refresh all report panels.
- On error, keep previous state and display error.

---

### Deposit Handler

```python
def handle_deposit(
    manager: AccountManager,
    account_id: str,
    amount: float | int | None,
) -> tuple[AccountManager, str, str, list[list[object]], list[list[object]], dict[str, object]]:
    ...
```

Outputs:

- `manager_state`
- status markdown/text
- summary markdown
- holdings dataframe
- transactions dataframe
- snapshot JSON

Behavior:

- Call `manager.deposit`.
- Refresh report outputs.

---

### Withdraw Handler

```python
def handle_withdraw(
    manager: AccountManager,
    account_id: str,
    amount: float | int | None,
) -> tuple[AccountManager, str, str, list[list[object]], list[list[object]], dict[str, object]]:
    ...
```

Behavior:

- Call `manager.withdraw`.
- Refresh report outputs.
- Show `InsufficientFundsError` messages cleanly.

---

### Buy Handler

```python
def handle_buy(
    manager: AccountManager,
    account_id: str,
    symbol: str,
    quantity: float | int | None,
) -> tuple[AccountManager, str, str, list[list[object]], list[list[object]], dict[str, object]]:
    ...
```

Behavior:

- Convert `quantity` to int.
- Call `manager.buy`.
- Refresh report outputs.
- Show insufficient cash errors cleanly.

---

### Sell Handler

```python
def handle_sell(
    manager: AccountManager,
    account_id: str,
    symbol: str,
    quantity: float | int | None,
) -> tuple[AccountManager, str, str, list[list[object]], list[list[object]], dict[str, object]]:
    ...
```

Behavior:

- Convert `quantity` to int.
- Call `manager.sell`.
- Refresh report outputs.
- Show insufficient shares errors cleanly.

---

### Refresh Report Handler

```python
def handle_refresh_report(
    manager: AccountManager,
    account_id: str,
    transaction_id_value: float | int | None,
) -> tuple[str, str, list[list[object]], list[list[object]], dict[str, object]]:
    ...
```

Outputs:

- status markdown/text
- summary markdown
- holdings dataframe
- transactions dataframe
- snapshot JSON

Behavior:

- If transaction id is empty, show current snapshot.
- If transaction id is supplied, show snapshot at that transaction id.
- Always show transaction list for the account.
- On error, display error and keep tables empty.

---

### Shared Report Builder

```python
def build_report_outputs(
    manager: AccountManager,
    account_id: str,
    transaction_id: int | None = None,
) -> tuple[str, list[list[object]], list[list[object]], dict[str, object]]:
    ...
```

Returns:

```text
summary_markdown
holdings_rows
transaction_rows
snapshot_json
```

---

## 4.5 UI Layout

### Global State

Inside `create_app()`:

```python
manager_state = gr.State(value=AccountManager())
```

### Header

Use:

```python
gr.Markdown("# Trading Simulation Account Manager")
```

Add a short instruction:

```text
Create an account, deposit funds, buy/sell shares, and view portfolio reports.
```

---

### Shared Active Account Section

At the top or in the Account tab:

Component:

```python
active_account_id = gr.Textbox(
    label="Active Account ID",
    placeholder="Create an account or enter an account id",
)
```

This avoids dynamic dropdown updates and keeps the app simple.

---

### Tab: Account

Inputs:

- Username textbox
- Initial deposit number
- Create account button

Components:

```python
username = gr.Textbox(label="Username", placeholder="e.g. Alice")
initial_deposit = gr.Number(label="Initial Deposit", value=10000, precision=2)
create_account_button = gr.Button(value="Create Account")
account_status = gr.Markdown(value="")
```

---

### Tab: Funds

Inputs:

- Amount number
- Deposit button
- Withdraw button

Components:

```python
fund_amount = gr.Number(label="Amount", value=1000, precision=2)
deposit_button = gr.Button(value="Deposit")
withdraw_button = gr.Button(value="Withdraw")
fund_status = gr.Markdown(value="")
```

---

### Tab: Trade

Inputs:

- Symbol dropdown
- Quantity number
- Buy button
- Sell button

Components:

```python
symbol = gr.Dropdown(
    label="Symbol",
    choices=["AAPL", "TSLA", "GOOGL"],
    value="AAPL",
    interactive=True,
)
quantity = gr.Number(label="Quantity", value=1, precision=0)
buy_button = gr.Button(value="Buy")
sell_button = gr.Button(value="Sell")
trade_status = gr.Markdown(value="")
```

---

### Tab: Reports

Inputs:

- Optional transaction id number
- Refresh button

Outputs:

- Summary markdown
- Holdings dataframe
- Transactions dataframe
- Snapshot JSON

Components:

```python
report_transaction_id = gr.Number(
    label="Historical Transaction ID Optional",
    value=None,
    precision=0,
)
refresh_button = gr.Button(value="Refresh Report")
report_status = gr.Markdown(value="")
summary = gr.Markdown(value="No account selected.")
holdings_table = gr.Dataframe(
    label="Holdings",
    headers=["Symbol", "Quantity", "Current Price", "Market Value"],
    value=[],
    interactive=False,
)
transactions_table = gr.Dataframe(
    label="Transactions",
    headers=["ID", "Timestamp", "Type", "Symbol", "Quantity", "Price", "Amount", "Cash After"],
    value=[],
    interactive=False,
)
snapshot_json = gr.JSON(label="Snapshot JSON", value={})
```

---

## 4.6 Event Wiring

Use `button.click(...)` with keyword arguments.

### Create Account

```python
create_account_button.click(
    fn=handle_create_account,
    inputs=[manager_state, username, initial_deposit],
    outputs=[
        manager_state,
        active_account_id,
        account_status,
        summary,
        holdings_table,
        transactions_table,
        snapshot_json,
    ],
)
```

### Deposit

```python
deposit_button.click(
    fn=handle_deposit,
    inputs=[manager_state, active_account_id, fund_amount],
    outputs=[
        manager_state,
        fund_status,
        summary,
        holdings_table,
        transactions_table,
        snapshot_json,
    ],
)
```

### Withdraw

```python
withdraw_button.click(
    fn=handle_withdraw,
    inputs=[manager_state, active_account_id, fund_amount],
    outputs=[
        manager_state,
        fund_status,
        summary,
        holdings_table,
        transactions_table,
        snapshot_json,
    ],
)
```

### Buy

```python
buy_button.click(
    fn=handle_buy,
    inputs=[manager_state, active_account_id, symbol, quantity],
    outputs=[
        manager_state,
        trade_status,
        summary,
        holdings_table,
        transactions_table,
        snapshot_json,
    ],
)
```

### Sell

```python
sell_button.click(
    fn=handle_sell,
    inputs=[manager_state, active_account_id, symbol, quantity],
    outputs=[
        manager_state,
        trade_status,
        summary,
        holdings_table,
        transactions_table,
        snapshot_json,
    ],
)
```

### Refresh Report

```python
refresh_button.click(
    fn=handle_refresh_report,
    inputs=[manager_state, active_account_id, report_transaction_id],
    outputs=[
        report_status,
        summary,
        holdings_table,
        transactions_table,
        snapshot_json,
    ],
)
```

---

## 5. Validation Script Design: `_validate.py`

The frontend engineer should create this file.

Purpose:

- Ensure the Gradio app can be imported and constructed.
- Do not launch the web server.

Required function:

```python
def main() -> None:
    """Import and construct the Gradio app for validation."""
```

Validation behavior:

- Import `gradio as gr`.
- Import `create_app` from `app`.
- Call `demo = create_app()`.
- Assert or check that `demo` is an instance of `gr.Blocks`.
- Print a short success message.

Entrypoint:

```python
if __name__ == "__main__":
    main()
```

Do not call `launch()` in `_validate.py`.

---

## 6. Tests Design: `test_account_management.py`

The test engineer should write unit tests for `account_management.py`.

Use only standard library testing tools. Prefer `unittest`.

Do not test the Gradio frontend here.

---

## 6.1 Test Setup Helpers

Create deterministic price providers for tests.

```python
def fixed_price_provider(prices: dict[str, Decimal]) -> Callable[[str], Decimal]:
    ...
```

Create deterministic clock for tests.

```python
class FakeClock:
    def __init__(self, start: datetime) -> None:
        ...
    def now(self) -> datetime:
        ...
    def advance_seconds(self, seconds: int) -> None:
        ...
```

The exact helper implementation is up to the test engineer.

---

## 6.2 Required Test Cases

### Price Function

```python
def test_get_share_price_supported_symbols(self) -> None:
    ...
```

Verify:

- `AAPL` returns `Decimal("150.00")`.
- `TSLA` returns `Decimal("250.00")`.
- `GOOGL` returns `Decimal("2800.00")`.
- Lowercase input works, e.g. `"aapl"`.

```python
def test_get_share_price_unknown_symbol_raises(self) -> None:
    ...
```

Verify unsupported symbol raises `UnknownSymbolError`.

---

### Account Creation

```python
def test_create_account_with_initial_deposit(self) -> None:
    ...
```

Verify:

- Cash balance equals initial deposit.
- Holdings are empty.
- Net contributions equals initial deposit.
- Portfolio value equals initial deposit.
- At least one transaction exists if initial deposit is positive.

```python
def test_create_account_rejects_negative_initial_deposit(self) -> None:
    ...
```

Verify negative initial deposit raises `ValidationError`.

---

### Deposits and Withdrawals

```python
def test_deposit_increases_cash_and_net_contributions(self) -> None:
    ...
```

```python
def test_withdraw_decreases_cash_and_net_contributions(self) -> None:
    ...
```

```python
def test_withdraw_cannot_exceed_cash_balance(self) -> None:
    ...
```

Verify:

- `InsufficientFundsError` is raised.
- Cash balance remains unchanged after failed withdrawal.

```python
def test_deposit_rejects_non_positive_amount(self) -> None:
    ...
```

```python
def test_withdraw_rejects_non_positive_amount(self) -> None:
    ...
```

---

### Buying Shares

```python
def test_buy_shares_decreases_cash_and_increases_holdings(self) -> None:
    ...
```

Example:

- Start with `1000`.
- Buy `2` AAPL at `150`.
- Cash becomes `700`.
- Holdings become `{"AAPL": 2}`.
- Transaction type is `BUY`.

```python
def test_buy_rejects_insufficient_funds(self) -> None:
    ...
```

Example:

- Start with `100`.
- Try to buy `1` AAPL at `150`.
- Raise `InsufficientFundsError`.
- Cash and holdings unchanged.

```python
def test_buy_rejects_invalid_quantity(self) -> None:
    ...
```

---

### Selling Shares

```python
def test_sell_shares_increases_cash_and_decreases_holdings(self) -> None:
    ...
```

Example:

- Start with `1000`.
- Buy `2` AAPL.
- Sell `1` AAPL.
- Cash returns from `700` to `850`.
- Holdings become `{"AAPL": 1}`.

```python
def test_sell_all_shares_removes_symbol_from_holdings(self) -> None:
    ...
```

```python
def test_sell_rejects_insufficient_shares(self) -> None:
    ...
```

Verify:

- `InsufficientSharesError` is raised.
- Cash and holdings unchanged.

```python
def test_sell_rejects_invalid_quantity(self) -> None:
    ...
```

---

### Portfolio Value and Profit/Loss

```python
def test_portfolio_value_is_cash_plus_holdings_value(self) -> None:
    ...
```

Example:

- Start with `1000`.
- Buy `2` AAPL at `150`.
- Cash `700`.
- Holdings value `300`.
- Total value `1000`.

```python
def test_profit_loss_with_unchanged_prices_is_zero(self) -> None:
    ...
```

Example:

- Start with `1000`.
- Buy AAPL.
- Fixed prices unchanged.
- Profit/loss `0`.

```python
def test_profit_loss_changes_when_price_provider_changes(self) -> None:
    ...
```

Use a mutable test price provider:

- Start with AAPL at `100`.
- Deposit `1000`.
- Buy `5` AAPL for `500`.
- Change AAPL price to `120`.
- Holdings value becomes `600`.
- Cash is `500`.
- Total value `1100`.
- Net contributions `1000`.
- Profit/loss `100`.

---

### Historical Reporting

```python
def test_holdings_at_transaction_id(self) -> None:
    ...
```

Example sequence:

1. Deposit or create with `1000`.
2. Buy `2` AAPL.
3. Buy `1` TSLA.
4. Sell `1` AAPL.

Verify:

- Holdings at transaction id after step 2: `{"AAPL": 2}`.
- Holdings at final transaction id: `{"AAPL": 1, "TSLA": 1}`.

```python
def test_cash_balance_at_transaction_id(self) -> None:
    ...
```

```python
def test_snapshot_at_transaction_id(self) -> None:
    ...
```

```python
def test_historical_query_rejects_both_as_of_and_transaction_id(self) -> None:
    ...
```

Verify `ValidationError`.

---

### Transaction Listing

```python
def test_list_transactions_returns_chronological_order(self) -> None:
    ...
```

```python
def test_list_transactions_can_filter_by_type(self) -> None:
    ...
```

```python
def test_list_transactions_can_filter_by_symbol(self) -> None:
    ...
```

---

### AccountManager

```python
def test_account_manager_creates_unique_account_ids(self) -> None:
    ...
```

```python
def test_account_manager_get_missing_account_raises(self) -> None:
    ...
```

```python
def test_account_manager_delegates_deposit_withdraw_buy_sell(self) -> None:
    ...
```

```python
def test_account_manager_snapshot(self) -> None:
    ...
```

---

## 7. Engineer Assignments

## 7.1 `backend_engineer`

Implement `account_management.py`.

Responsibilities:

1. Implement all exceptions.
2. Implement `get_share_price(symbol)`.
3. Implement validation helpers.
4. Implement `TransactionType`.
5. Implement dataclasses:
   - `Transaction`
   - `AccountSnapshot`
   - `AccountState`
6. Implement `Account`.
7. Implement `AccountManager`.
8. Ensure no Gradio dependency in backend.
9. Ensure all money calculations use `Decimal`.
10. Ensure invalid operations do not mutate state.
11. Ensure all list/dict-returning public methods return copies.
12. Ensure timestamps are timezone-aware UTC datetimes if possible.

Backend completion criteria:

- Backend imports cleanly.
- Unit tests pass.
- All invalid operations raise the specified exception types.
- Historical replay produces correct cash, holdings, value, and profit/loss.

---

## 7.2 `frontend_engineer`

Implement `app.py` and `_validate.py`.

Responsibilities for `app.py`:

1. Import backend types and functions from `account_management.py`.
2. Implement formatting helpers.
3. Implement input parsing helpers.
4. Implement all Gradio event handlers.
5. Implement `create_app() -> gr.Blocks`.
6. Build the UI using Gradio 6 Blocks.
7. Wire all button click events.
8. Ensure the app only launches under `if __name__ == "__main__":`.

Responsibilities for `_validate.py`:

1. Import `create_app`.
2. Construct the app.
3. Assert/check it is a `gr.Blocks`.
4. Do not launch it.

Frontend completion criteria:

- `python _validate.py` succeeds.
- `python app.py` launches the Gradio app.
- User can create an account, deposit, withdraw, buy, sell, and refresh reports.
- Errors are shown in the UI rather than crashing the app.
- Report tables update after operations.

---

## 7.3 `test_engineer`

Implement `test_account_management.py`.

Responsibilities:

1. Use `unittest`.
2. Test backend only.
3. Cover all required test cases listed above.
4. Include tests for exceptions and non-mutation on failed operations.
5. Include tests for historical reporting by transaction id.
6. Include tests with an injected mutable price provider to verify profit/loss changes.

Test completion criteria:

- Tests run with standard test discovery.
- Tests are deterministic.
- Tests do not depend on Gradio.
- Tests pass against the completed backend.

Recommended commands:

```bash
uv run python -m unittest test_account_management.py
```

and for frontend validation:

```bash
uv run python _validate.py
```

---

## 8. Acceptance Criteria

The system is complete when:

1. `account_management.py` supports:
   - Account creation.
   - Deposits.
   - Withdrawals.
   - Buying.
   - Selling.
   - Current holdings.
   - Historical holdings.
   - Current profit/loss.
   - Historical profit/loss.
   - Transaction listing.
2. Invalid operations are prevented:
   - Cannot withdraw more cash than available.
   - Cannot buy shares without enough cash.
   - Cannot sell shares not owned.
3. Fixed prices are available for:
   - `AAPL`
   - `TSLA`
   - `GOOGL`
4. Unit tests pass.
5. Gradio app constructs successfully with `_validate.py`.
6. Gradio app runs with `python app.py`.
7. UI operations update summary, holdings, transactions, and JSON snapshot.