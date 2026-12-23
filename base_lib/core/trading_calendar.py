from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pandas_market_calendars as mcal


NYSE = mcal.get_calendar("NYSE")
NY_TZ = ZoneInfo("America/New_York")


def last_trading_date(
    dt: date = None,
    include_today: bool = False
) -> date:

    dt = dt or datetime.now(NY_TZ).date()

    days = NYSE.valid_days(
        start_date=dt - timedelta(days=15),
        end_date=dt if include_today else dt - timedelta(days=1)
    )

    return days[-1].date()


def next_trading_date(dt: date = None) -> date:

    dt = dt or datetime.now(NY_TZ).date()

    days = NYSE.valid_days(
        start_date=dt + timedelta(days=1),
        end_date=dt + timedelta(days=15)
    )

    return days[0].date()


def is_trading_date(dt: date = None) -> bool:

    dt = dt or datetime.now(NY_TZ).date()

    return not NYSE.valid_days(dt, dt).empty


def last_completed_trading_date() -> date:

    now = datetime.now(NY_TZ)

    schedule = NYSE.schedule(
        start_date=now.date() - timedelta(days=15),
        end_date=now.date()
    )

    completed = schedule[schedule["market_close"] <= now]

    return completed.index[-1].date()

if __name__ == "__main__":
    print(last_trading_date())
    print(next_trading_date())
    print(is_trading_date())
    print(last_completed_trading_date())