from typing import Callable, Any, Optional, Type

'''
Key Points:
__enter__/__exit__: These methods allow you to use the class within a with statement, mimicking the structure of a try-catch-finally block.
Parameterization: The class accepts the try_block, catch_block, and finally_block as callable functions, which you can define as needed.
Exception Handling: You can specify the type of exception to catch via the exception_type parameter (defaults to Exception).
This approach makes it easy to wrap any block of code with exception handling logic in a reusable and structured way.
'''

class TryCatchFinally_0:
    """Legacy context manager; intentionally retains its original suppression behavior."""

    def __init__(self, try_block: Callable,
                 catch_block: Optional[Callable[[Exception], Any]] = None,
                 finally_block: Optional[Callable] = None,
                 exception_type: Type[Exception] = Exception):
        self.try_block = try_block
        self.catch_block = catch_block
        self.finally_block = finally_block
        self.exception_type = exception_type
        return

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        try:
            self.try_block()
        except self.exception_type as e:
            if self.catch_block:
                self.catch_block(e)
        finally:
            if self.finally_block:
                self.finally_block()
        return True  # Prevents the exception from propagating


# Usage example
def try_logic():
    print("Executing try block")
    raise ValueError("An error occurred")


def handle_exception(e: Exception):
    print(f"Caught exception: {e}")
    return


def final_logic():
    print("Executing finally block")
    return





'''
How it works:
You instantiate TryCatchFinally with the blocks you want for try, catch, and finally.
Call the run() method to execute the logic in sequence.
This approach doesn’t require a context manager (with statement) and gives a more traditional object-oriented style.
'''

class TryCatchFinally_v2:
    """Legacy simple runner; use TryCatchFinally for result and error state."""

    def __init__(self, try_block: Callable,
                 catch_block: Optional[Callable[[Exception], Any]] = None,
                 finally_block: Optional[Callable] = None):
        self.try_block = try_block
        self.catch_block = catch_block
        self.finally_block = finally_block
        return

    def run(self):
        """Legacy callback wrapper; retained for existing callers."""
        try:
            self.try_block()
        except Exception as e:
            if self.catch_block:
                self.catch_block(e)
        finally:
            if self.finally_block:
                self.finally_block()
        return

'''
try_block: Callable – The function containing the primary logic to be executed.
catch_block: Callable[[Exception, Any], Any] (optional) – A function to handle exceptions. It receives the exception and the result (if available) from try_block.
finally_block: Callable[[Any], Any] (optional) – A function to execute after the try or catch blocks, usually for cleanup or final steps. It receives the result from try_block (if available).
result: Any – The value returned by the try_block. Available only after the run() method is called.
'''
from dataclasses import dataclass, field
from typing import Callable, Optional, Any

@dataclass
class TryCatchFinally:
    """Reusable callback runner with debugger-friendly result and error state."""

    try_block: Callable
    catch_block: Optional[Callable[[Exception, Any], Any]] = None
    finally_block: Optional[Callable[[Any], Any]] = None
    result: Any = None  # To store the result of try_block
    raise_on_error: bool = False
    exception: bool = field(init=False, default=False, compare=False)
    last_exception: Optional[Exception] = field(init=False, default=None, repr=False, compare=False)

    def reset(self):
        """Clear the result and error state before each run."""
        self.result = None
        self.exception = False
        self.last_exception = None
        return

    def default_exception(self):
        print("Issue with process")
        self.exception = True
        return
    def default_finally(self):
        print("Finally")
        return
    def run(self, *args, **kwargs):
        """Run the callbacks; keep the result in self.result.

        Try-block errors retain legacy handling unless raise_on_error is set.
        Catch/finally callback errors are not silently suppressed.
        """
        try:
            self.reset()
            self.result = self.try_block(*args, **kwargs)
        except Exception as ex:
            self.exception = True
            self.last_exception = ex
            if self.catch_block:
                self.catch_block(ex, self.result, *args, **kwargs)
            self.default_exception()
            if self.raise_on_error:
                raise
        finally:
            if self.finally_block:
                self.finally_block(self.result, *args, **kwargs)
            self.default_finally()
            # Never return from finally: doing so would swallow exceptions.
        return

# Function to simulate the try block
def simple_try_logic(*args, **kwargs):
    print(f"Executing try logic with args: {args} and kwargs: {kwargs}")
    result = (sum(args), max(args), min(args))
    return result

def div_try_logic(n, d):
    print(f"Executing try logic with args: {n} and kwargs: {d}")
    result = n / d
    return result

# Function to simulate the catch block
def simple_handle_exception(e, result=None, *args, **kwargs):
    print(f"Handling exception: {e}")
    if result:
        print(f"Partial result before exception: {result}")
    return

# Function to simulate the finally block
def simple_final_logic(result=None, *args, **kwargs):
    print(f"Executing finally block with result: {result}")
    if result:
        sum_result, max_result, min_result = result
        print(f"Sum: {sum_result}, Max: {max_result}, Min: {min_result}")
    return

# Retain the example object for callers that import it; do not run it on import.
tcf = TryCatchFinally(try_block=div_try_logic)

if __name__ == "__main__":
    with TryCatchFinally_0(try_logic, handle_exception, final_logic):
        pass

    example = TryCatchFinally(
        try_block=simple_try_logic,
        catch_block=simple_handle_exception,
        finally_block=simple_final_logic,
    )
    example.run(10, 20, 30)
    print(f"Try block result: {example.result}")
    tcf.run(3, 2)
    print(f"div_try_logic: {tcf.result}")
    tcf.run(3, 0)
    print(f"div_try_logic: {tcf.result}")
