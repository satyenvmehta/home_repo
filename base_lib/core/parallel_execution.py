import os
from dataclasses import dataclass, field
import concurrent.futures
from typing import Callable, Any, Optional, Union


@dataclass
class ParallelExecutor:
    """Context-managed executor with a Future-based submit and ordered map interface."""

    max_workers: Optional[int] = None  # Optional max workers limit
    executor: Optional[Union[concurrent.futures.ThreadPoolExecutor, concurrent.futures.ProcessPoolExecutor]] = field(
        init=False, default=None)

    def __enter__(self):
        """ Initialize the executor in the subclass. """
        raise NotImplementedError("Subclasses must implement this method.")

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Wait for workers and clear the executor, even if shutdown fails."""
        if self.executor is not None:
            try:
                self.executor.shutdown(wait=True)
            finally:
                self.executor = None
        # None does not suppress exceptions raised inside the with block.
        return

    def execute(self, func: Callable, *args: Any, **kwargs: Any):
        """ Submits a function to the executor for parallel execution. """
        if self.executor is None:
            raise RuntimeError("Executor not initialized. Use within a context manager.")
        future = self.executor.submit(func, *args, **kwargs)
        return future

    def map(self, func: Callable, iterable):
        """Return the ordered result iterator; worker errors surface on iteration."""
        if self.executor is None:
            raise RuntimeError("Executor not initialized. Use within a context manager.")
        results = self.executor.map(func, iterable)
        return results
import threading

@dataclass
class ThreadParallelExecutor(ParallelExecutor):
    lock: threading.Lock = field(init=False, default_factory=threading.Lock)

    def __enter__(self):
        """Start a thread pool; reject nested entry into the same instance."""
        if self.executor is not None:
            raise RuntimeError("Executor already initialized.")
        self.executor = concurrent.futures.ThreadPoolExecutor(max_workers=self.max_workers)
        return self
import multiprocessing

@dataclass
class ProcessParallelExecutor(ParallelExecutor):
    lock: multiprocessing.Lock = field(init=False, default_factory=multiprocessing.Lock)

    def __enter__(self):
        """Start a process pool; functions must be picklable on Windows."""
        if self.executor is not None:
            raise RuntimeError("Executor already initialized.")
        self.executor = concurrent.futures.ProcessPoolExecutor(max_workers=self.max_workers)
        return self


def sample_task(x):
    print(threading.get_ident())
    result = x * x
    return result


if __name__ == '__main__':

    # exe = ProcessParallelExecutor(max_workers=4)
    # res = exe.map(sample_task, range(10))
    # print(list(res))
    # Using multithreading
    with ThreadParallelExecutor(max_workers=4) as executor:
        results = executor.map(sample_task, range(10))
        print("Threading results:", list(results))

    # Using multiprocessing
    with ProcessParallelExecutor(max_workers=4) as executor:
        results = executor.map(sample_task, range(10))
        print("Multiprocessing results:", list(results))
