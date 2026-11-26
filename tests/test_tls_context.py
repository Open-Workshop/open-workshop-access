from __future__ import annotations

import os
import pathlib
import ssl
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
from open_workshop_access import manager_client


class ManagerTlsContextTests(unittest.TestCase):
    def tearDown(self):
        manager_client._verified_ssl_context.cache_clear()

    def test_verified_context_is_reused(self):
        manager_client._verified_ssl_context.cache_clear()
        first = manager_client._verified_ssl_context()
        self.assertIs(first, manager_client._verified_ssl_context())
        self.assertTrue(first.check_hostname)
        self.assertEqual(first.verify_mode, ssl.CERT_REQUIRED)

    def test_custom_trust_store_is_respected(self):
        manager_client._verified_ssl_context.cache_clear()
        marker = object()
        with patch.dict(os.environ, {"SSL_CERT_FILE": "/custom/ca.pem"}), patch.object(
            manager_client.ssl, "create_default_context", return_value=marker
        ) as create:
            self.assertIs(manager_client._verified_ssl_context(), marker)
        create.assert_called_once_with(cafile="/custom/ca.pem")
