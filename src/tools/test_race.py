import unittest
from unittest.mock import MagicMock, patch
from threading import Lock

import concurrent_test as lab


class RaceTests(unittest.TestCase):
    def test_connection_failure_aborts_group(self):
        lock = Lock()
        connections = iter([MagicMock(), None, MagicMock()])

        def connect():
            with lock:
                c = next(connections)
            if c is None:
                raise ConnectionError()
            return c

        with patch.object(lab, "connect", connect), patch.object(lab,"require_lab"), patch.object(lab,"hold_stock") as hold:
            failures = lab.race(1,[1,2,3],"safe","rc")
            self.assertEqual(failures, {"Connection":1,"BrokenBarrier":2})
            hold.assert_not_called()

    def test_reset_refused(self):
        c = MagicMock()
        c.execute.return_value.fetchone.return_value = ("public", ["public"])
        with patch.dict(lab.os.environ,DROPHOLD_LAB="1"):
            with self.assertRaises(lab.InvalidInputError):
                lab.reset_drop(c,1)
        c.transaction.assert_not_called()


if __name__ == "__main__":
    unittest.main()
