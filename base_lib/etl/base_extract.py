"""Contract for application-specific output delivery."""
from base_lib.common.std import ABC, abstractmethod, dataclass
from base_lib.etl.etl_models import ETLContext, ExtractResult


@dataclass
class BaseExtract(ABC):
    """Contract for application-specific output delivery."""

    name: str

    @abstractmethod
    def run(self, context: ETLContext) -> ExtractResult:
        raise NotImplementedError


def main():
    """Offline extraction example returning a summary in memory."""
    import pandas as pd

    class TradeSummaryExtract(BaseExtract):
        def run(self, context: ETLContext) -> ExtractResult:
            total = context.TransformedData["Value"].sum()
            result = ExtractResult(self.name, {"total": total}, True)
            return result

    context = ETLContext(TransformedData=pd.DataFrame({"Value": [20, 60]}))
    extractor = TradeSummaryExtract("trade-summary")
    result = extractor.run(context)
    print("Extract success:", result.IsSuccess)
    print("Total:", result.Outputs["total"])
    return


if __name__ == "__main__":
    main()
