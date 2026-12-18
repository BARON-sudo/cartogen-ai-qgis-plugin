"""The sidecar-memory SQLite handle must be closed even when a statement fails (a leaked handle keeps the file locked on Windows)."""
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

from cartogen_ai.core.agent import memory


class TestSidecarConnectionClosed(unittest.TestCase):
    def test_connection_closed_after_success_and_after_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "m.sqlite")
            with memory._closing_connection(path) as conn:
                conn.execute("create table t (x)")
                conn.execute("insert into t values (1)")
            with self.assertRaises(sqlite3.ProgrammingError):
                conn.execute("select 1")                       # closed after a normal exit
            with self.assertRaises(ZeroDivisionError), memory._closing_connection(path) as conn2:
                conn2.execute("insert into t values (2)")
                raise ZeroDivisionError
            with self.assertRaises(sqlite3.ProgrammingError):
                conn2.execute("select 1")                      # closed after an error too
            with memory._closing_connection(path) as conn3:
                self.assertEqual(conn3.execute("select count(*) from t").fetchone()[0], 1)   # the failed write rolled back; the first committed

    def test_manager_failure_does_not_leak_handle(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(memory.SpatialMemoryManager, "_get_db_path", return_value=os.path.join(tmp, "m.sqlite")):
                mgr = memory.SpatialMemoryManager()
            opened = []
            real = sqlite3.connect

            def spy(*a, **k):
                c = real(*a, **k)
                opened.append(c)
                return c
            with mock.patch.object(memory.sqlite3, "connect", spy):
                mgr._db_path = os.path.join(tmp, "m.sqlite")
                with mock.patch.object(memory, "is_project_memory_persist_enabled", return_value=True):
                    mgr.store_project_note("k", "v")
                    # no table -> statement raises inside the with block
                    os.remove(mgr._db_path)
                    mgr.log_spatial_action("a", "b")
            for c in opened:
                with self.assertRaises(sqlite3.ProgrammingError):
                    c.execute("select 1")


if __name__ == "__main__":
    unittest.main()
