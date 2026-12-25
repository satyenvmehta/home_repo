# TS 1A - Independent Trade System foundation

Date: 2026-12-25

TS is a new package in home_repo. It shares base_lib with tp but does
not import tp or common_include. This phase replaces the *proposal*
Phase 7A.1; the user did not apply that proposal. Do not download or
apply tp_phase7a1.zip.

## New files

- ts/__init__.py
- ts/core/__init__.py
- ts/core/ticker.py
- ts/core/ticker_registry.py
- ts/core/ticker_policy.py
- tests/test_ts_ticker_1a.py

No existing source file or test is overwritten. The future ts/market
package will be added in TS 1B.

## Example

    from ts.core.ticker import Ticker, SecurityType
    from ts.core.ticker_registry import TickerRegistry
    from ts.core.ticker_policy import TickerPolicy

    registry = TickerRegistry()
    ticker = registry.register(Ticker(" aapl ", SecurityType.STOCK))

    assert registry.get("AAPL") is ticker
    assert registry.get(" aapl ") is ticker
    assert registry.symbols() == ["AAPL"]

    policy = TickerPolicy()
    eligible = policy.can_fetch_market_data(ticker)

base_lib integration is available where useful:

    from base_lib.core.base_classes import BaseString

    ticker = Ticker.from_value(BaseString("AAPL"),
                               security_type=SecurityType.STOCK)
    wrapped = ticker.as_base_string()

## Design rules

1. The dependency direction is tp -> base_lib <- ts. Business-specific
   configuration in common_include or base_lib.core.files_include is not
   imported into ts.
2. Ticker is an immutable dataclass. The symbol is canonical uppercase
   text; punctuation and historical identifiers (including numeric-
   leading values) remain intact. Blank, non-text and embedded control
   characters are rejected. Market provider aliases are not merged.
3. Ticker does not inherit from mutable BaseObject: immutability protects
   registry key integrity and frozen dataclasses cannot inherit from
   non-frozen BaseObject. BaseString is available through from_value and
   as_base_string, with no dependency on legacy trade symbol wrappers.
4. SecurityType is explicit and defaults to UNKNOWN. The symbol's
   formatting alone cannot reliably classify a security. Options are
   separate identities from the underlying, with parsing and provider
   conversion deferred until required.
5. Ticker metadata (name, exchange, currency, security type) is not
   part of identity equality/hash. The current registry uses one
   normalized symbol per TS universe; exchange/currency-qualified keys
   are a future extension if multiple venues require them.
6. TickerRegistry composes BaseDict. It is created per application run,
   not a global singleton. Repeated registration of identical metadata
   returns the existing object. Different metadata requires explicit
   register(ticker, replace=True); old holders retain the old immutable
   record. get() returns None for an absent valid symbol. get_or_create()
   accepts text or BaseString and creates an UNKNOWN identity if missing.
7. TickerPolicy separates identity from operation eligibility. Its
   configurable *example software defaults* allow STOCK and ETF for
   market-data retrieval and STOCK for screening; exclusions are
   explicit. They are not trading advice or a provider capability
   guarantee. UNKNOWN can be allowed deliberately for future provider
   discovery. No live fetch or trade is performed by this phase.
8. The core modules do not contain market price, account, transaction,
   position, or Redis details. Keep package initializers lightweight.
   Use base_lib.common.std as S and explicit peer imports.

## Debugger-friendly module examples

Each functional TS source module includes a main() function and an
if __name__ == "__main__": guard. Run from home_repo:

    python -m ts.core.ticker
    python -m ts.core.ticker_registry
    python -m ts.core.ticker_policy

These examples use synthetic local objects, meaningful print output,
assertions, inspectable intermediate variables and an explicit return.
No network, persistent writes or market data are used. A source module
import never triggers its demo; package __init__.py files remain
lightweight. Prefer module execution rather than sys.path adjustments
when launching from the terminal. Future functional TS modules should
follow the same pattern, using fake dependencies for demos where needed.

## Application and checks

From the existing home_repo (after Phase 6B):

1. Extract the ZIP into a temporary folder.
2. Copy the new ts directory to the repository root.
3. Copy tests/test_ts_ticker_1a.py into tests/.
4. Copy this changelog into docs/TS1A_CHANGELOG.md.
5. Run:

       python -m unittest discover -s tests -p "test_ts_ticker_1a.py" -v
       python -m base_lib.common.dependency_check
       python -m unittest discover -s tests -p "test_*.py" -q

   The TS test suite includes the circular dependency checker invoked
   against ts specifically, static checks against legacy imports, and
   subprocess tests blocking tp, common_include, Redis, Yahoo Finance
   and the old application file configuration.

All 202 regression tests passed on Python 3.10 (180 prior + 22 TS),
including two new tests for module demonstrations and import-time silence. The base_lib checker reported 0 errors and two existing
wildcard warnings. The TS dependency test reported no errors or warnings.

No existing tp, common_include or base_lib source file is changed.
The original TP application is not executed during these tests; there
are no real brokerage files, Redis connections, or network calls.

## Next phase

TS 1B - Market Data Model and Redis Repository.

Introduce the MarketData record and the OO repository as a separate
package below ts/market. Preserve the existing Redis field structure and
mrkt: key namespace for read compatibility where appropriate; do not
overwrite or flush the working TP cache during development. A new
writer will be validated using fake Redis and/or a separate namespace
before integration.
