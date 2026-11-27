## Test Summary

- **Test file:** `test_account_management.py`
- **Final backend test run:** 26 ran, 26 passed, 0 failed, 0 errored
- **Frontend construction check:** `_validate.py` passed; `create_app()` constructed successfully as `gr.Blocks`

**Coverage:** Fixed share prices, symbol normalization, account creation, deposits, withdrawals, buys, sells, invalid operation non-mutation, portfolio value, profit/loss, historical reporting, transaction filtering, and `AccountManager` delegation.

**Backend defects found/fixed:** No backend code changes were required; the existing backend passed the expanded unit test suite.

**Known gaps:** No direct tests for `app.py`, per instruction. The extra CSV export UI/API remains present; `_validate.py` still succeeds and this QA item is non-blocking.