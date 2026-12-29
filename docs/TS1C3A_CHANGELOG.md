# TS1C.3A - Handle yfinance invalid ISIN constructor error

The local option identifier AAL261231C13 triggered:
ValueError: Invalid ISIN number: AAL261231C13

yfinance appears to interpret the identifier as an ISIN. The provider
now handles only that exact symbol-specific constructor error as no
usable provider data. The classification service records NO_DATA and
continues with other symbols. The original Security Master record is
retained as UNKNOWN unless explicitly classified through trusted data.
No automatic symbol rewrite, option classification, or option quote
support has been added. Other ValueErrors and existing provider error
and rate-limit handling are unchanged.

Temporary/explicit bypass: add --skip-reference AAL261231C13 to the existing
ticker_universe_service command. This skips classification of that symbol
without removing it from the Security Master.

25 Yahoo adapter tests passed including three new regression tests
(precise exception, unrelated error propagation, continuing registration).
The constructor behavior was reproduced with a mock; no live Yahoo I/O
or actual Redis writes were made. Full suite not rerun in this hotfix.

Files:
- ts/market/yahoo_finance_provider.py
- tests/test_ts_yahoo_provider_1b4.py
- TS1C3A_CHANGELOG.md (copy to docs/)
