"""Contract for application-specific transformations."""
from base_lib.common.std import ABC, abstractmethod, dataclass
from base_lib.etl.etl_models import ETLContext, TransformResult


@dataclass
class BaseTransform(ABC):
    """Contract for application-specific transformations."""

    name: str

    @abstractmethod
    def run(self, context: ETLContext) -> TransformResult:
        raise NotImplementedError


def main():
    """Offline transformation example using synthetic trade records."""
    import pandas as pd

    class TradeValueTransform(BaseTransform):
        def run(self, context: ETLContext) -> TransformResult:
            df = context.get_main("trades").copy()
            df["Value"] = df["Quantity"] * df["Price"]
            result = TransformResult(self.name, df, len(df), True)
            return result

    context = ETLContext(MainData={"trades": pd.DataFrame({"Quantity": [2, 3], "Price": [10, 20]})})
    transformer = TradeValueTransform("trade-value")
    result = transformer.run(context)
    print("Transform success:", result.IsSuccess)
    print(result.OutputData)
    return


if __name__ == "__main__":
    main()
