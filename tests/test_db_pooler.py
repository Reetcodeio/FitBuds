"""Hosted connections must work with Supabase's transaction pooler."""

import os
import unittest
from unittest.mock import MagicMock, patch

import psycopg

from api import db


class PoolerConnectionTest(unittest.TestCase):
    def test_hosted_transactions_disable_session_prepared_statements(self):
        conn = MagicMock()
        with (
            patch.object(db, "LOCAL", False),
            patch.dict(os.environ, DATABASE_URL="postgresql://example.invalid/test"),
            patch.object(psycopg, "connect", return_value=conn) as connect,
        ):
            with db.transaction() as transaction:
                self.assertIs(transaction.conn, conn)

        self.assertIsNone(connect.call_args.kwargs["prepare_threshold"])
        conn.commit.assert_called_once()
        conn.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
