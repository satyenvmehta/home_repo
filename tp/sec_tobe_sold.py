from dataclasses import dataclass, field
from datetime import date
from enum import Enum

from base_lib.core.base_classes import BaseObject
from base_lib.core.base_container_classes import BaseList

class SignalType(str, Enum):
    DRAWDOWN = "DRAWDOWN"
    IDLE = "IDLE"
    RELATIVE_WEAKNESS = "RELATIVE_WEAKNESS"
    WEAK_GROWTH = "WEAK_GROWTH"
    DIVIDEND_RISK = "DIVIDEND_RISK"
    MARKET_WEAKNESS = "MARKET_WEAKNESS"


class SignalLevel(str, Enum):
    WATCH = "WATCH"
    REVIEW = "REVIEW"
    HIGH = "HIGH"


class SellAction(str, Enum):
    HOLD = "HOLD"
    WATCH = "WATCH"
    REVIEW = "REVIEW"
    SELL_CANDIDATE = "SELL_CANDIDATE"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"


@dataclass
class SecurityMetrics(BaseObject):
    symbol: str
    asOf: date

    currentPrice: float | None = None
    high52Week: float | None = None

    # All percentage values use percentage points: 12.5 means 12.5%.
    totalReturn6M: float | None = None
    sp500TotalReturn6M: float | None = None
    sectorTotalReturn6M: float | None = None

    revenueGrowthYoY: float | None = None
    fcfGrowthYoY: float | None = None

    dividendYield: float | None = None
    fcfPayoutRatio: float | None = None

    marketRegime: str | None = None

    @property
    def dropFrom52WeekHighPct(self) -> float | None:
        if (
            self.currentPrice is None
            or self.high52Week is None
            or self.high52Week <= 0
        ):
            return None

        return 100 * (1 - self.currentPrice / self.high52Week)

    @property
    def excessReturnSP500_6M(self) -> float | None:
        if self.totalReturn6M is None or self.sp500TotalReturn6M is None:
            return None

        return self.totalReturn6M - self.sp500TotalReturn6M

    @property
    def excessReturnSector_6M(self) -> float | None:
        if self.totalReturn6M is None or self.sectorTotalReturn6M is None:
            return None

        return self.totalReturn6M - self.sectorTotalReturn6M


@dataclass
class SecuritySignal(BaseObject):
    signalType: SignalType
    level: SignalLevel
    reason: str


class SecuritySignals(BaseList):
    pass


@dataclass
class SecurityAssessment(BaseObject):
    metrics: SecurityMetrics
    signals: SecuritySignals = field(default_factory=SecuritySignals)
    action: SellAction = SellAction.HOLD
    evaluatedRules: int = 0
    missingRules: list[str] = field(default_factory=list)

@dataclass
class SellPolicy(BaseObject):
    drawdownWatchPct: float = 20.0
    drawdownHighPct: float = 40.0

    idleMaxAbsReturn6M: float = 3.0
    idleMinUnderperformancePct: float = 8.0

    relativeWeaknessPct: float = 15.0
    weakRevenueGrowthPct: float = 0.0
    weakFcfGrowthPct: float = 0.0

    maxFcfPayoutRatio: float = 100.0

@dataclass
class SecurityAnalyzer(BaseObject):
    policy: SellPolicy = field(default_factory=SellPolicy)

    def securityToBeSold(
        self,
        metrics: SecurityMetrics,
    ) -> SecurityAssessment:

        result = SecurityAssessment(metrics=metrics)

        self.checkDrawdown(result)
        self.checkIdle(result)
        self.checkRelativeStrength(result)
        self.checkGrowth(result)
        self.checkDividend(result)
        self.checkMarket(result)

        result.action = self.determineAction(result)

        return result

    def addSignal(self, result, signalType, level, reason):
        result.signals.append(
            SecuritySignal(signalType, level, reason)
        )

    def checkDrawdown(self, result):
        drop = result.metrics.dropFrom52WeekHighPct

        if drop is None:
            result.missingRules.append("DRAWDOWN")
            return

        result.evaluatedRules += 1

        if drop >= self.policy.drawdownHighPct:
            level = SignalLevel.HIGH
        elif drop >= self.policy.drawdownWatchPct:
            level = SignalLevel.WATCH
        else:
            return

        self.addSignal(
            result,
            SignalType.DRAWDOWN,
            level,
            f"{drop:.1f}% below 52-week high",
        )

    def checkIdle(self, result):
        m = result.metrics
        excess = m.excessReturnSector_6M

        # Fall back to S&P 500 when sector data is unavailable.
        benchmark = "sector"

        if excess is None:
            excess = m.excessReturnSP500_6M
            benchmark = "S&P 500"

        if m.totalReturn6M is None or excess is None:
            result.missingRules.append("IDLE")
            return

        result.evaluatedRules += 1

        if (
            abs(m.totalReturn6M) <= self.policy.idleMaxAbsReturn6M
            and excess <= -self.policy.idleMinUnderperformancePct
        ):
            self.addSignal(
                result,
                SignalType.IDLE,
                SignalLevel.REVIEW,
                f"6M total return {m.totalReturn6M:.1f}%; "
                f"lagged {benchmark} by {-excess:.1f} points",
            )

    def checkRelativeStrength(self, result):
        excess = result.metrics.excessReturnSP500_6M

        if excess is None:
            result.missingRules.append("RELATIVE_STRENGTH")
            return

        result.evaluatedRules += 1

        if excess <= -self.policy.relativeWeaknessPct:
            self.addSignal(
                result,
                SignalType.RELATIVE_WEAKNESS,
                SignalLevel.REVIEW,
                f"Underperformed S&P 500 by {-excess:.1f} points",
            )

    def checkGrowth(self, result):
        m = result.metrics

        if m.revenueGrowthYoY is None or m.fcfGrowthYoY is None:
            result.missingRules.append("GROWTH")
            return

        result.evaluatedRules += 1

        if (
            m.revenueGrowthYoY < self.policy.weakRevenueGrowthPct
            and m.fcfGrowthYoY < self.policy.weakFcfGrowthPct
        ):
            self.addSignal(
                result,
                SignalType.WEAK_GROWTH,
                SignalLevel.HIGH,
                f"Revenue growth {m.revenueGrowthYoY:.1f}%; "
                f"FCF growth {m.fcfGrowthYoY:.1f}%",
            )

    def checkDividend(self, result):
        m = result.metrics

        if m.dividendYield is None:
            result.missingRules.append("DIVIDEND")
            return

        if m.dividendYield <= 0:
            result.evaluatedRules += 1
            return

        if m.fcfPayoutRatio is None:
            result.missingRules.append("DIVIDEND")
            return

        result.evaluatedRules += 1

        if m.fcfPayoutRatio > self.policy.maxFcfPayoutRatio:
            self.addSignal(
                result,
                SignalType.DIVIDEND_RISK,
                SignalLevel.REVIEW,
                f"FCF payout ratio {m.fcfPayoutRatio:.1f}%",
            )

    def checkMarket(self, result):
        regime = result.metrics.marketRegime

        if regime is None:
            result.missingRules.append("MARKET")
            return

        result.evaluatedRules += 1

        if regime.upper() == "BEAR":
            self.addSignal(
                result,
                SignalType.MARKET_WEAKNESS,
                SignalLevel.WATCH,
                "Broad market is in a bear regime",
            )

    def determineAction(self, result):
        signals = list(result.signals)
        types = {s.signalType for s in signals}

        # Fundamental deterioration plus independent price weakness.
        if (
            SignalType.WEAK_GROWTH in types
            and (
                SignalType.DRAWDOWN in types
                or SignalType.RELATIVE_WEAKNESS in types
            )
        ):
            return SellAction.SELL_CANDIDATE

        if any(
            s.level in (SignalLevel.REVIEW, SignalLevel.HIGH)
            for s in signals
        ):
            return SellAction.REVIEW

        if signals:
            return SellAction.WATCH

        if result.missingRules:
            return SellAction.INSUFFICIENT_DATA

        return SellAction.HOLD

metrics = SecurityMetrics(
    symbol="TEST",
    asOf=date(2026, 11, 26),
    currentPrice=98.0,
    high52Week=120.0,
    totalReturn6M=1.5,
    sp500TotalReturn6M=14.0,
    sectorTotalReturn6M=12.0,
    revenueGrowthYoY=8.0,
    fcfGrowthYoY=5.0,
    dividendYield=2.0,
    fcfPayoutRatio=45.0,
    marketRegime="BULL",
)

result = SecurityAnalyzer().securityToBeSold(metrics)

print(result.action.value)

for signal in result.signals:
    print(signal.signalType.value, signal.reason)