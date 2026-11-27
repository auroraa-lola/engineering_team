from __future__ import annotations

from decimal import Decimal, InvalidOperation

import gradio as gr

from account_management import AccountError, AccountManager, SUPPORTED_SYMBOLS, get_share_price

DEFAULT_INITIAL_DEPOSIT = Decimal("10000")


def parse_optional_transaction_id(value: float | int | None) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("Transaction ID must be a whole number.")
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError("Transaction ID must be a whole number.") from exc
    if number != number.to_integral_value():
        raise ValueError("Transaction ID must be a whole number.")
    parsed = int(number)
    if parsed < 1:
        raise ValueError("Transaction ID must be at least 1.")
    return parsed


def parse_quantity(value: float | int | None) -> int:
    if value is None or isinstance(value, bool):
        raise ValueError("Quantity must be a whole positive integer.")
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError("Quantity must be a whole positive integer.") from exc
    if number != number.to_integral_value():
        raise ValueError("Quantity must be a whole positive integer.")
    quantity = int(number)
    if quantity <= 0:
        raise ValueError("Quantity must be greater than zero.")
    return quantity


def stringify_error(error: Exception) -> str:
    if isinstance(error, (AccountError, ValueError)):
        return str(error).strip() or "Operation failed."
    return "An unexpected error occurred. Please try again."


def format_money(value: Decimal) -> str:
    return f"${value:,.2f}"


def format_percent(value: Decimal | None) -> str:
    return "N/A" if value is None else f"{value:.2f}%"


def _color_for_profit_loss(value: Decimal) -> str | None:
    if value > 0:
        return "#1a7f37"
    if value < 0:
        return "#d1242f"
    return None


def _styled_value(value: str, color: str | None) -> str:
    if color is None:
        return value
    return f'<span style="color: {color}; font-weight: 700;">{value}</span>'


def snapshot_to_markdown(snapshot) -> str:
    color = _color_for_profit_loss(snapshot.profit_loss)
    profit_loss_value = _styled_value(format_money(snapshot.profit_loss), color)
    profit_loss_percent_value = "N/A" if snapshot.profit_loss_percent is None else _styled_value(format_percent(snapshot.profit_loss_percent), color)
    return "\n".join([
        "## Account Summary",
        f"- **Account ID:** {snapshot.account_id}",
        f"- **Username:** {snapshot.username}",
        f"- **As Of:** {snapshot.as_of.isoformat()}",
        f"- **Cash Balance:** {format_money(snapshot.cash_balance)}",
        f"- **Holdings Value:** {format_money(snapshot.holdings_value)}",
        f"- **Total Value:** {format_money(snapshot.total_value)}",
        f"- **Net Contributions:** {format_money(snapshot.net_contributions)}",
        f"- **Profit/Loss:** {profit_loss_value}",
        f"- **Profit/Loss %:** {profit_loss_percent_value}",
    ])


def snapshot_to_json(snapshot) -> dict[str, object]:
    return {
        "account_id": snapshot.account_id,
        "username": snapshot.username,
        "as_of": snapshot.as_of.isoformat(),
        "cash_balance": str(snapshot.cash_balance),
        "holdings": {symbol: quantity for symbol, quantity in snapshot.holdings.items()},
        "holdings_value": str(snapshot.holdings_value),
        "total_value": str(snapshot.total_value),
        "net_contributions": str(snapshot.net_contributions),
        "profit_loss": str(snapshot.profit_loss),
        "profit_loss_percent": None if snapshot.profit_loss_percent is None else str(snapshot.profit_loss_percent),
    }


def holdings_to_rows(snapshot) -> list[list[object]]:
    rows: list[list[object]] = []
    for symbol in sorted(snapshot.holdings):
        quantity = snapshot.holdings[symbol]
        current_price = get_share_price(symbol)
        rows.append([symbol, quantity, format_money(current_price), format_money(current_price * quantity)])
    return rows


def transactions_to_rows(transactions) -> list[list[object]]:
    rows: list[list[object]] = []
    for tx in transactions:
        rows.append([tx.transaction_id, tx.timestamp.isoformat(), tx.type.value, tx.symbol or "", tx.quantity, "" if tx.price is None else format_money(tx.price), format_money(tx.amount), format_money(tx.cash_balance_after)])
    return rows


def build_report_outputs(manager, account_id, transaction_id=None):
    account_id = str(account_id).strip()
    if not account_id:
        raise ValueError("Please select or create an account first.")
    snapshot = manager.get_snapshot(account_id) if transaction_id is None else manager.get_snapshot_at(account_id, transaction_id=transaction_id)
    return snapshot_to_markdown(snapshot), holdings_to_rows(snapshot), transactions_to_rows(manager.list_transactions(account_id)), snapshot_to_json(snapshot)


def _empty_report():
    return "No account selected.", [], [], {}


def handle_create_account(manager, username, initial_deposit):
    try:
        account = manager.create_account(username, initial_deposit=initial_deposit)
        summary, holdings_rows, transaction_rows, snapshot_json = build_report_outputs(manager, account.account_id)
        return manager, account.account_id, f"✅ Account created: {account.account_id}", summary, holdings_rows, transaction_rows, snapshot_json
    except Exception as error:
        return manager, "", f"⚠️ {stringify_error(error)}", *_empty_report()


def handle_deposit(manager, account_id, amount):
    try:
        account_id = str(account_id).strip()
        manager.deposit(account_id, amount)
        summary, holdings_rows, transaction_rows, snapshot_json = build_report_outputs(manager, account_id)
        return manager, f"✅ Deposit successful for {account_id}.", summary, holdings_rows, transaction_rows, snapshot_json
    except Exception as error:
        return manager, f"⚠️ {stringify_error(error)}", *_empty_report()


def handle_withdraw(manager, account_id, amount):
    try:
        account_id = str(account_id).strip()
        manager.withdraw(account_id, amount)
        summary, holdings_rows, transaction_rows, snapshot_json = build_report_outputs(manager, account_id)
        return manager, f"✅ Withdrawal successful for {account_id}.", summary, holdings_rows, transaction_rows, snapshot_json
    except Exception as error:
        return manager, f"⚠️ {stringify_error(error)}", *_empty_report()


def handle_buy(manager, account_id, symbol, quantity):
    try:
        account_id = str(account_id).strip()
        quantity = parse_quantity(quantity)
        manager.buy(account_id, symbol, quantity)
        summary, holdings_rows, transaction_rows, snapshot_json = build_report_outputs(manager, account_id)
        return manager, f"✅ Bought {quantity} {symbol} for {account_id}.", summary, holdings_rows, transaction_rows, snapshot_json
    except Exception as error:
        return manager, f"⚠️ {stringify_error(error)}", *_empty_report()


def handle_sell(manager, account_id, symbol, quantity):
    try:
        account_id = str(account_id).strip()
        quantity = parse_quantity(quantity)
        manager.sell(account_id, symbol, quantity)
        summary, holdings_rows, transaction_rows, snapshot_json = build_report_outputs(manager, account_id)
        return manager, f"✅ Sold {quantity} {symbol} for {account_id}.", summary, holdings_rows, transaction_rows, snapshot_json
    except Exception as error:
        return manager, f"⚠️ {stringify_error(error)}", *_empty_report()


def handle_refresh_report(manager, account_id, transaction_id_value):
    try:
        transaction_id = parse_optional_transaction_id(transaction_id_value)
        summary, holdings_rows, transaction_rows, snapshot_json = build_report_outputs(manager, account_id, transaction_id=transaction_id)
        return "✅ Report refreshed.", summary, holdings_rows, transaction_rows, snapshot_json
    except Exception as error:
        return f"⚠️ {stringify_error(error)}", *_empty_report()


def handle_export_transactions_csv(manager, account_id):
    try:
        csv_text = manager.export_transactions_csv(str(account_id).strip())
        return "✅ CSV export ready.", csv_text
    except Exception as error:
        return f"⚠️ {stringify_error(error)}", ""


def create_app() -> gr.Blocks:
    with gr.Blocks(title="Trading Simulation Account Manager") as demo:
        manager_state = gr.State(value=AccountManager())
        gr.Markdown("# Trading Simulation Account Manager\nCreate a paper-trading account, manage cash, buy and sell fixed-price symbols, and review holdings, transactions, and snapshots.")
        with gr.Row():
            with gr.Column(scale=2):
                active_account_id = gr.Textbox(label="Active Account ID", placeholder="Create an account or enter an account id")
            with gr.Column(scale=1):
                gr.Markdown("**Fixed Prices**\n\n" f"- AAPL: {format_money(get_share_price('AAPL'))}\n" f"- TSLA: {format_money(get_share_price('TSLA'))}\n" f"- GOOGL: {format_money(get_share_price('GOOGL'))}")
        with gr.Tabs():
            with gr.Tab("Account"):
                with gr.Row():
                    with gr.Column():
                        username = gr.Textbox(label="Username", placeholder="e.g. Alice")
                        initial_deposit = gr.Number(label="Initial Deposit", value=float(DEFAULT_INITIAL_DEPOSIT), precision=2)
                        create_account_button = gr.Button("Create Account", variant="primary")
                    account_status = gr.Markdown()
            with gr.Tab("Funds"):
                with gr.Row():
                    with gr.Column():
                        amount = gr.Number(label="Amount", value=1000, precision=2)
                        with gr.Row():
                            deposit_button = gr.Button("Deposit", variant="primary")
                            withdraw_button = gr.Button("Withdraw")
                    fund_status = gr.Markdown()
            with gr.Tab("Trade"):
                with gr.Row():
                    with gr.Column():
                        symbol = gr.Dropdown(label="Symbol", choices=list(SUPPORTED_SYMBOLS), value="AAPL")
                        quantity = gr.Number(label="Quantity", value=1, precision=0)
                        with gr.Row():
                            buy_button = gr.Button("Buy", variant="primary")
                            sell_button = gr.Button("Sell")
                    trade_status = gr.Markdown()
            with gr.Tab("Reports"):
                report_transaction_id = gr.Number(label="Optional Transaction ID", value=None, precision=0)
                refresh_button = gr.Button("Refresh Report", variant="primary")
                report_status = gr.Markdown()
                summary = gr.Markdown(value="No account selected.")
                holdings_table = gr.Dataframe(label="Holdings", headers=["Symbol", "Quantity", "Current Price", "Market Value"], value=[], interactive=False)
                transactions_table = gr.Dataframe(label="Transactions", headers=["ID", "Timestamp", "Type", "Symbol", "Quantity", "Price", "Amount", "Cash After"], value=[], interactive=False)
                snapshot_json = gr.JSON(label="Snapshot JSON", value={})
                export_button = gr.Button("Export Transactions CSV", variant="secondary")
                export_status = gr.Markdown()
                csv_output = gr.Textbox(label="CSV Export", lines=12, interactive=False)
        create_account_button.click(fn=handle_create_account, inputs=[manager_state, username, initial_deposit], outputs=[manager_state, active_account_id, account_status, summary, holdings_table, transactions_table, snapshot_json])
        deposit_button.click(fn=handle_deposit, inputs=[manager_state, active_account_id, amount], outputs=[manager_state, fund_status, summary, holdings_table, transactions_table, snapshot_json])
        withdraw_button.click(fn=handle_withdraw, inputs=[manager_state, active_account_id, amount], outputs=[manager_state, fund_status, summary, holdings_table, transactions_table, snapshot_json])
        buy_button.click(fn=handle_buy, inputs=[manager_state, active_account_id, symbol, quantity], outputs=[manager_state, trade_status, summary, holdings_table, transactions_table, snapshot_json])
        sell_button.click(fn=handle_sell, inputs=[manager_state, active_account_id, symbol, quantity], outputs=[manager_state, trade_status, summary, holdings_table, transactions_table, snapshot_json])
        refresh_button.click(fn=handle_refresh_report, inputs=[manager_state, active_account_id, report_transaction_id], outputs=[report_status, summary, holdings_table, transactions_table, snapshot_json])
        export_button.click(fn=handle_export_transactions_csv, inputs=[manager_state, active_account_id], outputs=[export_status, csv_output])
    return demo


if __name__ == "__main__":
    create_app().launch()
