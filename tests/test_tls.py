"""Exercise the controller's API against local TLS, without GPIO or PiKVM."""

import ast
import contextlib
import http.server
import importlib.util
import io
import json
import os
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

CONTROLLER = Path(__file__).resolve().parents[1] / "src" / "pikvm_keybow.py"
KEYBOW_IMPORT_FIX = (
    "import keybow only inside main() so tests can import src/pikvm_keybow.py"
)


def imports_keybow(node):
    if isinstance(node, ast.Import):
        return any(alias.name.split(".")[0] == "keybow" for alias in node.names)
    if isinstance(node, ast.ImportFrom):
        return (node.module or "").split(".")[0] == "keybow"
    return False


def keybow_import_lines_outside_main(tree):
    lines = []

    def walk(node, inside_main):
        inside = inside_main or (
            isinstance(node, ast.FunctionDef) and node.name == "main"
        )
        if imports_keybow(node) and not inside:
            lines.append(node.lineno)
        for child in ast.iter_child_nodes(node):
            walk(child, inside)

    walk(tree, False)
    return lines


def load_controller():
    spec = importlib.util.spec_from_file_location("pikvm_keybow_under_test", CONTROLLER)
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except ModuleNotFoundError as error:
        name = error.name or ""
        if name == "keybow" or name.startswith("keybow."):
            raise AssertionError(KEYBOW_IMPORT_FIX) from error
        raise
    except SystemExit as error:
        raise AssertionError(
            "sys.exit runs at import; check configuration inside main() "
            "so tests can import src/pikvm_keybow.py"
        ) from error
    if "keybow" in sys.modules:
        raise AssertionError(KEYBOW_IMPORT_FIX)
    return module


class TLSRequests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        openssl = shutil.which("openssl")
        if not openssl:
            raise unittest.SkipTest("OpenSSL is required for the local TLS fixture")
        cls.temporary = tempfile.TemporaryDirectory(prefix="keybow-tls-")
        cls.addClassCleanup(cls.temporary.cleanup)
        root = Path(cls.temporary.name)
        cls.certificate = root / "server.pem"
        key = root / "server.key"
        subprocess.run(
            [
                openssl,
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-keyout",
                str(key),
                "-out",
                str(cls.certificate),
                "-days",
                "1",
                "-subj",
                "/CN=localhost",
                "-config",
                os.devnull,
                "-addext",
                "subjectAltName=DNS:localhost",
                "-addext",
                "basicConstraints=critical,CA:TRUE",
                "-addext",
                "keyUsage=critical,digitalSignature,keyCertSign",
                "-addext",
                "extendedKeyUsage=serverAuth",
            ],
            check=True,
            capture_output=True,
            env={"PATH": os.defpath},
        )
        cls.hits = []
        cls.paths = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def respond(self):
                cls.hits.append(self.command)
                cls.paths.append(self.path)
                body = json.dumps({"result": {"summary": {"active_port": 3}}}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        Handler.do_GET = Handler.respond
        Handler.do_POST = Handler.respond

        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cls.certificate, key)
        cls.server.socket = context.wrap_socket(cls.server.socket, server_side=True)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.addClassCleanup(cls.stop_server)
        cls.controller = load_controller()

    @classmethod
    def stop_server(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def setUp(self):
        # Keep user proxy, CA, home and account configuration out of the test.
        environment = patch.dict(
            os.environ,
            {
                "NO_PROXY": "localhost,127.0.0.1",
                "PIKVM_HOST": f"https://localhost:{self.server.server_port}",
                "PIKVM_USER": "synthetic-user",
                "PIKVM_PASS": "synthetic-password",
            },
            clear=True,
        )
        environment.start()
        self.addCleanup(environment.stop)
        self.hits.clear()
        self.paths.clear()

    def call(self, name, *args):
        with contextlib.redirect_stdout(io.StringIO()):
            return getattr(self.controller, name)(*args)

    def test_untrusted_certificate_stops_both_requests_before_http(self):
        self.assertIsNone(self.call("get_current_port"))
        self.assertFalse(self.call("set_port", 2))
        self.assertEqual(self.hits, [])

    def test_configured_ca_accepts_both_requests(self):
        os.environ["REQUESTS_CA_BUNDLE"] = str(self.certificate)
        self.assertEqual(self.call("get_current_port"), 3)
        self.assertTrue(self.call("set_port", 2))
        self.assertEqual(self.hits, ["GET", "POST"])

    def test_trusted_certificate_with_wrong_hostname_stops_both_requests(self):
        os.environ["REQUESTS_CA_BUNDLE"] = str(self.certificate)
        os.environ["PIKVM_HOST"] = f"https://127.0.0.1:{self.server.server_port}"
        self.assertIsNone(self.call("get_current_port"))
        self.assertFalse(self.call("set_port", 2))
        self.assertEqual(self.hits, [])

    def test_trailing_slash_on_host_does_not_double_slash(self):
        os.environ["REQUESTS_CA_BUNDLE"] = str(self.certificate)
        os.environ["PIKVM_HOST"] = f"https://localhost:{self.server.server_port}/"
        self.assertEqual(self.call("get_current_port"), 3)
        self.assertEqual(self.paths, ["/api/switch"])

    def test_plaintext_http_is_refused_in_request_layer_without_sending_basic_auth(
        self,
    ):
        for bad_host in (
            "http://pikvm.invalid",
            "HTTP://pikvm.invalid",
            " http://pikvm.invalid",
            "pikvm.invalid",
            "https://user:pass@pikvm.invalid",
        ):
            with self.subTest(host=bad_host):
                os.environ["PIKVM_HOST"] = bad_host
                with patch.object(self.controller.requests, "request") as mock_req:
                    with self.assertRaises(ValueError):
                        self.controller.pikvm_request("GET", "/api/switch")
                    self.assertIsNone(self.call("get_current_port"))
                    self.assertFalse(self.call("set_port", 2))
                    mock_req.assert_not_called()

    def test_go_prev_and_go_next_reject_out_of_range_port_counts(self):
        for bad_total in (0, -1, 21, True, False, "0", "21", "bad"):
            with self.subTest(total=bad_total):
                with self.assertRaises(ValueError):
                    self.controller.go_prev(bad_total)
                with self.assertRaises(ValueError):
                    self.controller.go_next(bad_total)
        self.assertEqual(self.hits, [])

    def test_get_current_port_rejects_malformed_active_port(self):
        for bad_active in (None, "3", True, -2):
            with self.subTest(active_port=bad_active):
                fake_resp = unittest.mock.Mock()
                fake_resp.json.return_value = {
                    "result": {"summary": {"active_port": bad_active}}
                }
                with patch.object(
                    self.controller, "pikvm_request", return_value=fake_resp
                ):
                    self.assertIsNone(self.call("get_current_port"))


class KeybowStaysOutOfImport(unittest.TestCase):
    def test_source_imports_keybow_only_inside_main(self):
        tree = ast.parse(CONTROLLER.read_text(encoding="utf-8"))
        lines = keybow_import_lines_outside_main(tree)
        self.assertEqual(lines, [], f"{KEYBOW_IMPORT_FIX} (lines {lines})")

    def test_module_level_import_is_rejected(self):
        sample = "import " + "keybow\n"
        self.assertEqual(keybow_import_lines_outside_main(ast.parse(sample)), [1])

    def test_loading_the_controller_does_not_import_keybow(self):
        load_controller()
        self.assertNotIn("keybow", sys.modules, KEYBOW_IMPORT_FIX)


if __name__ == "__main__":
    unittest.main()
