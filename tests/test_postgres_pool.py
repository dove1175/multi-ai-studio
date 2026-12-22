import unittest
from unittest.mock import patch, MagicMock
import psycopg
from psycopg_pool import PoolTimeout
from multi_ai_studio.repositories.postgres import PostgresConversationRepository
from multi_ai_studio.database.config import PostgresSettings
from multi_ai_studio.domain.exceptions import StorageConnectionError, StorageTransactionError

class PoolTests(unittest.TestCase):
    def test_bound_pool_reuses_borrows_and_closes(self):
        with patch('multi_ai_studio.repositories.postgres.ConnectionPool') as pool:
            repo=PostgresConversationRepository(PostgresSettings(password='test-only'),pool_size=10)
            for _ in range(3):repo.check_connection()
            self.assertEqual(pool.return_value.connection.call_count,3)
            self.assertEqual(pool.call_args.kwargs['max_size'],10)
            self.assertEqual(pool.call_args.kwargs['max_waiting'],40)
            pool.return_value.open.assert_called_once_with(wait=True,timeout=5)
            repo.close();pool.return_value.close.assert_called_once()
    def test_acquisition_timeout_is_sanitized(self):
        with patch('multi_ai_studio.repositories.postgres.ConnectionPool') as pool:
            repo=PostgresConversationRepository(PostgresSettings(password='test-only'),pool_size=1)
            pool.return_value.connection.side_effect=PoolTimeout('private diagnostic')
            with self.assertRaises(StorageConnectionError) as err:repo.check_connection()
            self.assertNotIn('private',str(err.exception))
    def test_database_error_returns_through_pool_context(self):
        with patch('multi_ai_studio.repositories.postgres.ConnectionPool') as pool:
            repo=PostgresConversationRepository(PostgresSettings(password='test-only'),pool_size=1)
            ctx=pool.return_value.connection.return_value
            ctx.__enter__.return_value.execute.side_effect=psycopg.OperationalError('private diagnostic')
            with self.assertRaises(StorageTransactionError):repo.check_connection()
            ctx.__exit__.assert_called_once()
    def test_startup_failure_closes_pool(self):
        with patch('multi_ai_studio.repositories.postgres.ConnectionPool') as pool:
            pool.return_value.open.side_effect=PoolTimeout('private')
            with self.assertRaises(StorageConnectionError):PostgresConversationRepository(PostgresSettings(password='test'),pool_size=1)
            pool.return_value.close.assert_called_once()

    def test_api_closes_only_repository_it_owns(self):
        from fastapi.testclient import TestClient
        from multi_ai_studio.api.app import create_app
        from multi_ai_studio.config import Settings
        owned=MagicMock()
        with patch('multi_ai_studio.api.app.build_repository',return_value=owned) as factory:
            with TestClient(create_app(Settings(),chatgpt_sessions=object())):pass
            factory.assert_called_once_with(Settings(),pool_size=10)
        owned.close.assert_called_once()
        injected=MagicMock()
        with TestClient(create_app(Settings(),repository=injected,chatgpt_sessions=object())):pass
        injected.close.assert_not_called()
