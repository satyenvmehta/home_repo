"""Phase 3 regression tests, compatible with unittest and pytest."""
from contextlib import redirect_stdout
from concurrent.futures import ThreadPoolExecutor
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
import logging
import os
import subprocess
import sys
import unittest

from base_lib.core.base_classes import BaseString, Logger
from base_lib.core.trycatchfinally import TryCatchFinally, TryCatchFinally_0, TryCatchFinally_v2
from base_lib.core.parallel_execution import ThreadParallelExecutor, ProcessParallelExecutor
from base_lib.core.sys_utils import Today, getPwd, setpath
from base_lib.core.PANDAS_UTILS import PandasUtil


def square(value):
    # Top-level functions are picklable for the Windows process pool.
    result = value * value
    return result


def fail_task(value):
    raise ValueError("worker failed")


class TestTryCatchFinally(unittest.TestCase):
    def test_result_and_callback_order(self):
        calls = []

        def run(x, multiplier=1):
            calls.append("try")
            result = x * multiplier
            return result

        def finish(result, *args, **kwargs):
            calls.append(("finally", result, args, kwargs))
            return

        tcf = TryCatchFinally(run, finally_block=finish)
        self.assertFalse(tcf.exception)
        self.assertIsNone(tcf.last_exception)
        self.assertIsNone(tcf.run(4, multiplier=3))
        self.assertEqual(tcf.result, 12)
        self.assertEqual(calls, ["try", ("finally", 12, (4,), {"multiplier": 3})])
        return

    def test_legacy_try_failure_with_catch(self):
        calls = []

        def catch(ex, result, *args, **kwargs):
            calls.append((type(ex), result, args))
            return

        def finish(result, *args, **kwargs):
            calls.append(("finally", result))
            return

        tcf = TryCatchFinally(fail_task, catch, finish)
        self.assertIsNone(tcf.run(7))
        self.assertTrue(tcf.exception)
        self.assertIsInstance(tcf.last_exception, ValueError)
        self.assertEqual(calls, [(ValueError, None, (7,)), ("finally", None)])
        return

    def test_legacy_try_failure_without_catch(self):
        tcf = TryCatchFinally(fail_task)
        self.assertIsNone(tcf.run(1))
        self.assertTrue(tcf.exception)
        self.assertIsNone(tcf.result)
        return

    def test_reusable_state_reset(self):
        tcf = TryCatchFinally(lambda x: 10 / x)
        tcf.run(0)
        self.assertTrue(tcf.exception)
        tcf.run(2)
        self.assertFalse(tcf.exception)
        self.assertIsNone(tcf.last_exception)
        self.assertEqual(tcf.result, 5)
        return

    def test_opt_in_reraise_and_cleanup(self):
        calls = []
        tcf = TryCatchFinally(fail_task, finally_block=lambda *args: calls.append("finally"),
                             raise_on_error=True)
        with self.assertRaisesRegex(ValueError, "worker failed"):
            tcf.run(1)
        self.assertEqual(calls, ["finally"])
        self.assertTrue(tcf.exception)
        return

    def test_catch_failure_propagates(self):
        calls = []

        def catch(*args):
            raise RuntimeError("catch failed")

        tcf = TryCatchFinally(fail_task, catch, lambda *args: calls.append("finally"))
        with self.assertRaisesRegex(RuntimeError, "catch failed"):
            tcf.run(1)
        self.assertEqual(calls, ["finally"])
        self.assertTrue(tcf.exception)
        return

    def test_finally_failure_propagates(self):
        tcf = TryCatchFinally(square, finally_block=lambda *args: fail_task(1))
        with self.assertRaisesRegex(ValueError, "worker failed"):
            tcf.run(2)
        self.assertEqual(tcf.result, 4)
        return

    def test_control_flow_exception_is_not_swallowed(self):
        def interrupt():
            raise KeyboardInterrupt()

        tcf = TryCatchFinally(interrupt)
        with self.assertRaises(KeyboardInterrupt):
            tcf.run()
        return

    def test_legacy_wrappers_still_execute_callbacks(self):
        calls = []
        with TryCatchFinally_0(lambda: calls.append("try"),
                               finally_block=lambda: calls.append("finally")):
            calls.append("body")
        TryCatchFinally_v2(lambda: calls.append("v2")).run()
        self.assertEqual(calls, ["body", "try", "finally", "v2"])
        return


class TestParallelExecution(unittest.TestCase):
    def test_thread_execute_and_map(self):
        with ThreadParallelExecutor(max_workers=2) as executor:
            future = executor.execute(square, 4)
            self.assertEqual(future.result(timeout=10), 16)
            results = list(executor.map(square, [3, 1, 2]))
            self.assertEqual(results, [9, 1, 4])
        self.assertIsNone(executor.executor)
        return

    def test_thread_worker_exception(self):
        with ThreadParallelExecutor(max_workers=2) as executor:
            future = executor.execute(fail_task, 1)
            with self.assertRaisesRegex(ValueError, "worker failed"):
                future.result(timeout=10)
            with self.assertRaisesRegex(ValueError, "worker failed"):
                list(executor.map(fail_task, [1]))
        return

    def test_execution_context_required(self):
        executor = ThreadParallelExecutor()
        with self.assertRaisesRegex(RuntimeError, "not initialized"):
            executor.execute(square, 1)
        with executor:
            self.assertEqual(executor.execute(square, 3).result(timeout=10), 9)
        with self.assertRaisesRegex(RuntimeError, "not initialized"):
            executor.map(square, [1])
        with executor:
            self.assertEqual(executor.execute(square, 2).result(timeout=10), 4)
        return

    def test_nested_entry_rejected_and_cleanup(self):
        executor = ThreadParallelExecutor()
        with executor:
            with self.assertRaisesRegex(RuntimeError, "already initialized"):
                executor.__enter__()
            self.assertEqual(executor.execute(square, 3).result(timeout=10), 9)
        self.assertIsNone(executor.executor)
        with self.assertRaisesRegex(ValueError, "body failed"):
            with executor:
                raise ValueError("body failed")
        self.assertIsNone(executor.executor)
        return

    def test_process_pool_real_workers(self):
        with ProcessParallelExecutor(max_workers=2) as executor:
            future = executor.execute(square, 5)
            self.assertEqual(future.result(timeout=30), 25)
            self.assertEqual(list(executor.map(square, [1, 2, 3])), [1, 4, 9])
            failed = executor.execute(fail_task, 1)
            with self.assertRaisesRegex(ValueError, "worker failed"):
                failed.result(timeout=30)
        self.assertIsNone(executor.executor)
        return


class TestLogger(unittest.TestCase):
    def tearDown(self):
        logger = getattr(self, "logger", None)
        if logger is not None:
            for handler in list(logger.handlers):
                logger.removeHandler(handler)
                handler.close()
        return

    def test_duplicate_handlers_are_prevented(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "app.log"
            name = "phase3-" + uuid4().hex
            # Close handlers before TemporaryDirectory removes the file on Windows.
            self.logger = Logger(name, path).get_logger()
            try:
                again = Logger(name, str(path)).get_logger()
                self.assertIs(self.logger, again)
                self.assertEqual(len(self.logger.handlers), 2)
                self.logger.info("only once")
                for handler in self.logger.handlers:
                    handler.flush()
                self.assertEqual(path.read_text(encoding="utf-8").count("only once"), 1)
            finally:
                self.tearDown()
        return

    def test_concurrent_logger_initialization(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "app.log"
            name = "phase3-" + uuid4().hex
            self.logger = logging.getLogger(name)
            try:
                with ThreadPoolExecutor(max_workers=4) as pool:
                    results = list(pool.map(lambda _: Logger(name, path).get_logger(), range(8)))
                self.assertTrue(all(log is self.logger for log in results))
                self.assertEqual(len(self.logger.handlers), 2)
            finally:
                self.tearDown()
        return

    def test_existing_console_handler_not_replaced(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "app.log"
            name = "phase3-" + uuid4().hex
            self.logger = logging.getLogger(name)
            external = logging.StreamHandler(StringIO())
            self.logger.addHandler(external)
            try:
                Logger(name, path)
                self.assertIn(external, self.logger.handlers)
                self.assertEqual(len(self.logger.handlers), 2)
            finally:
                self.tearDown()
        return


class TestCommonUtilities(unittest.TestCase):
    def test_imports_do_not_execute_demos(self):
        result = subprocess.run(
            [sys.executable, "-c", "import base_lib.core.trycatchfinally; import base_lib.core.sys_utils; import base_lib.core.PANDAS_UTILS"],
            capture_output=True, text=True, timeout=30, check=True,
        )
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "")
        return

    def test_today_and_working_directory(self):
        from datetime import date
        self.assertEqual(Today("%Y-%m-%d"), date.today().isoformat())
        self.assertEqual(getPwd(), os.getcwd())
        return

    def test_setpath_idempotent(self):
        with TemporaryDirectory() as directory:
            try:
                setpath(Path(directory))
                setpath(directory)
                self.assertEqual(sys.path.count(directory), 1)
            finally:
                sys.path.remove(directory)
        return

    def test_pandas_util_wrapped_and_raw_paths(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "data.csv"
            path.write_text("Symbol,Quantity\nA,1\nB,2\n", encoding="utf-8")
            wrapped = PandasUtil(BaseString(directory), BaseString("data.csv"))
            raw = PandasUtil(directory, "data.csv")
            self.assertEqual(wrapped.df["Quantity"].tolist(), [1, 2])
            self.assertEqual(raw.df["Symbol"].tolist(), ["A", "B"])
            self.assertEqual(wrapped.cvs_file, str(path))
            wrapped.df.index = [10, 20]
            wrapped.reset(drop=True)
            self.assertEqual(wrapped.df.index.tolist(), [0, 1])
            with redirect_stdout(StringIO()):
                wrapped.info()
        return


if __name__ == "__main__":
    unittest.main()
