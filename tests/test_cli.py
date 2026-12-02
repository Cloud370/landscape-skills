import json
import os
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch


SCRIPTS = Path(__file__).resolve().parents[1] / "skills/landscape-router/scripts"
CLIENTS = ((sys.executable, SCRIPTS / "landscape-api.py"), ("node", SCRIPTS / "landscape-api.mjs"))
WAN1 = "265a788c-ce2d-426d-9062-c13c44b60a06"
WAN2 = "10c55eba-97e8-43e8-a8f5-ff7064f75246"
FIXTURE_LINK_PASSWORD = "fixture-link-password"
WIFI_CONFIG = {"iface_name": "wlan0", "enable": True, "config": "wpa_passphrase=fixture-wifi-password"}
GATEWAY_RULE = {"id": "fixture-gateway-rule", "upstream": {
    "targets": [{"address": "192.0.2.20", "port": 8080}],
    "request_headers": [{"name": "X-Upstream-Key", "value": "fixture-upstream-key"}],
}}
PRIVATE_CONFIGS = {
    "/certs": ("list_certs", {"private_key": "fixture-certificate-key"}),
    "/cert-accounts": ("list_cert_accounts", {"account_private_key": "fixture-account-key"}),
    "/provider-profiles": ("list_provider_profiles", {"provider_config": {"api_token": "fixture-provider-key"}}),
}
REQUEST = {
    "required": True,
    "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Input"}}},
}
SPEC = {
    "openapi": "3.1.0",
    "info": {"version": "0.26.fixture"},
    "paths": {
        "/device/{id}": {
            "parameters": [{"in": "path", "name": "id", "required": True}],
            "post": {
                "operationId": "change_device",
                "tags": ["LAN Devices"],
                "parameters": [{"in": "query", "name": "note"}],
                "requestBody": REQUEST,
            },
        },
        "/download": {"get": {"operationId": "download"}},
        "/login": {"post": {"operationId": "login_handler", "requestBody": REQUEST}},
        "/gateway/rules": {
            "get": {"operationId": "list_gateway_rules"},
            "post": {"operationId": "create_gateway_rule", "requestBody": REQUEST},
        },
        "/gateway/rules/{id}": {
            "get": {"operationId": "get_gateway_rule",
                    "parameters": [{"in": "path", "name": "id", "required": True}]},
        },
        "/redirect": {"get": {"operationId": "redirect"}},
        "/dns/status": {"get": {"operationId": "get_dns_service_status"}},
        "/dns/upstreams": {"get": {"operationId": "get_dns_upstreams"}},
        "/lan/devices": {"get": {"operationId": "get_lan_devices"}},
        "/wan/links": {"get": {"operationId": "list_wan_links"}},
        "/wan/status": {"get": {"operationId": "get_all_wan_link_status"}},
        "/wifi/{iface_name}": {"get": {"operationId": "get_wifi_service_config",
                                       "parameters": [{"in": "path", "name": "iface_name", "required": True}]}},
        "/routing/status": {"get": {"operationId": "get_routing_status"}},
        "/upload": {"post": {"operationId": "upload", "requestBody": {
            "required": True, "content": {"multipart/form-data": {}}
        }}},
        **{path: {"get": {"operationId": name}} for path, (name, _) in PRIVATE_CONFIGS.items()},
    },
    "components": {"schemas": {"Input": {"properties": {"name": {"type": "string"}}}}},
}
DOCS = ('<!doctype html><script src="scalar.js"></script><script\n'
        'type="application/json" id="api-reference">\n' + json.dumps(SPEC) + '</script>').encode()


class Router(BaseHTTPRequestHandler):
    def respond(self, status, data=b"", headers=()):
        self.send_response(status)
        for key, value in headers:
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/router/api/docs":
            if self.headers.get("Authorization") is not None:
                self.respond(400)
            else:
                self.respond(200, DOCS)
        elif self.path == "/router/redirect":
            self.respond(302, headers=(("Location", "/router/download"),))
        elif self.path == "/router/download" and self.headers.get("Authorization") == "Bearer fixture":
            self.respond(200, b"\x00\xff")
        elif self.path == "/router/dns/status":
            self.respond(200, b'{"data":{"t":"failed"}}')
        elif self.path == "/router/dns/upstreams":
            data = [{"id": "lab-upstream", "name": "日常 DNS", "mode": {"t": "https", "http_endpoint": "/dns-query"}}]
            self.respond(200, json.dumps({"data": data}).encode())
        elif self.path == "/router/dns/flows":
            self.respond(200, b'{"data":[{"flow_id":7,"phase":"running","revision":42}]}')
        elif self.path == "/router/dns/bad-status":
            self.respond(200, b'{"data":[]}')
        elif self.path == "/router/lan/devices":
            data = [{"entry_id": "entry-a", "device_id": "binding-a", "display_name": "书房电脑",
                     "ipv4": {"ip": "192.0.2.10"}, "online": True},
                    {"display_name": "客厅", "online": False, "ipv6_addrs": [{"ip": "2001:db8::8"}]}]
            self.respond(200, json.dumps({"data": data}).encode())
        elif self.path == "/router/wan/links" and self.headers.get("Authorization") == "Bearer fixture":
            data = [{"id": WAN1, "name": "宽带一", "attach_iface_name": "wan1",
                     "kind": {"t": "pppoe_native", "requested_mru": 1492, "password": FIXTURE_LINK_PASSWORD}},
                    {"id": WAN2, "name": "宽带二", "attach_iface_name": "wan2"}]
            self.respond(200, json.dumps({"data": data}).encode())
        elif self.path == "/router/wan/status":
            data = {WAN1: {"state": "failed", "session": {"t": "failed"}},
                    WAN2: {"state": "running", "session": {"t": "running"}}}
            self.respond(200, json.dumps({"data": data}).encode())
        elif self.path == "/router/wifi/wlan0" and self.headers.get("Authorization") == "Bearer fixture":
            self.respond(200, json.dumps({"data": WIFI_CONFIG}).encode())
        elif (self.path in ("/router/gateway/rules", f"/router/gateway/rules/{GATEWAY_RULE['id']}")
              and self.headers.get("Authorization") == "Bearer fixture"):
            data = [GATEWAY_RULE] if self.path.endswith("/rules") else GATEWAY_RULE
            self.respond(200, json.dumps({"data": data}).encode())
        elif self.path == "/router/routing/status":
            data = {"ipv4_wan": [{"owner": {"Link": WAN2}, "health": "unhealthy",
                                  "info": {"iface_name": "wan2", "ifindex": 7, "iface_ip": "198.51.101.2",
                                                                  "gateway_ip": "198.51.101.1", "default_route": True}},
                                 {"owner": {"Link": WAN1}, "info": {"iface_name": "wan1", "default_route": False}}],
                    "ipv6_wan": []}
            self.respond(200, json.dumps({"data": data}).encode())
        elif self.path.removeprefix("/router") in PRIVATE_CONFIGS and self.headers.get("Authorization") == "Bearer fixture":
            _, config = PRIVATE_CONFIGS[self.path.removeprefix("/router")]
            self.respond(200, json.dumps({"data": [config]}).encode())
        else:
            self.respond(401, b'{"error_id":"auth.invalid_token","message":"fixture-internal-detail"}')

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == "/router/login":
            if self.headers.get("Authorization") is not None:
                self.respond(400)
            else:
                self.respond(200, b'{"data":{"token":"fixture"}}')
        elif self.headers.get("Authorization") != "Bearer fixture":
            self.respond(401)
        elif self.path == "/router/upload":
            self.respond(200, body)
        elif self.path == "/router/gateway/rules":
            self.respond(200, json.dumps({"data": json.loads(body)}).encode())
        else:
            self.respond(200, json.dumps({"route": self.path, "body": json.loads(body)}).encode())

    def log_message(self, *_):
        pass


class CLI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Router)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.thread.join()
        cls.server.server_close()

    def run_cli(self, cli, *args, body=None, authenticated=True, token="fixture", token_file=None, configured=None):
        address = f"http://127.0.0.1:{self.server.server_port}/router"
        env = dict(os.environ, LANDSCAPE_URL=address if configured is None else configured)
        if configured == "":
            env.pop("LANDSCAPE_URL")
        env.pop("LANDSCAPE_TOKEN_FILE", None)
        env.pop("LANDSCAPE_TOKEN", None)
        if authenticated:
            env["LANDSCAPE_TOKEN"] = token
        if token_file is not None:
            env["LANDSCAPE_TOKEN_FILE"] = str(token_file)
        return subprocess.run([*cli, *args], input=body, capture_output=True, env=env, timeout=10)

    @unittest.skipUnless(socket.has_ipv6 and shutil.which("openssl"), "IPv6 and openssl are needed for the TLS fixture")
    def test_ipv6_management_address_verifies_certificate_ip(self):
        class IPv6Server(ThreadingHTTPServer):
            address_family = socket.AF_INET6

        try:
            listener = IPv6Server(("::1", 0), Router)
        except OSError as error:
            self.skipTest(f"IPv6 loopback unavailable: {error}")

        with listener, tempfile.TemporaryDirectory() as directory:
            address = f"https://[::1]:{listener.server_port}/router"
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            listener.socket = context.wrap_socket(listener.socket, server_side=True)
            thread = threading.Thread(target=listener.serve_forever, daemon=True)
            thread.start()
            try:
                for label, cert_ip in (("matching", "::1"), ("different", "::2")):
                    cert = Path(directory) / f"{label}.pem"
                    key = Path(directory) / f"{label}.key"
                    config = Path(directory) / "cert.cnf"
                    config.write_text("[req]\nprompt = no\ndistinguished_name = subject\nx509_extensions = extensions\n"
                                      "[subject]\nCN = router.example\n[extensions]\n"
                                      f"basicConstraints = critical,CA:TRUE\nsubjectAltName = IP:{cert_ip}\n")
                    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                                    "-config", config,
                                    "-keyout", key, "-out", cert], capture_output=True, check=True, timeout=8)
                    context.load_cert_chain(cert, key)
                    for cli in CLIENTS:
                        with self.subTest(runtime=cli[0], certificate=label):
                            result = self.run_cli(cli, "--url", address, "--ca", cert, "info", authenticated=False)
                            if label == "matching":
                                self.assertEqual(result.returncode, 0, result.stderr)
                                self.assertEqual(json.loads(result.stdout)["version"], "0.26.fixture")
                            else:
                                self.assertNotEqual(result.returncode, 0)
                                self.assertEqual(result.stdout, b"")
            finally:
                listener.shutdown()
                thread.join()

    def test_discovery_and_local_spec(self):
        for cli in CLIENTS:
            with self.subTest(runtime=cli[0]), tempfile.TemporaryDirectory() as root:
                source = Path(root) / "openapi.json"
                source.write_bytes(self.run_cli(cli, "spec").stdout)
                info = json.loads(self.run_cli(cli, "--spec", source, "info").stdout)
                self.assertEqual(info, {"version": "0.26.fixture", "openapi": "3.1.0", "operations": 18})
                search = json.loads(self.run_cli(cli, "--spec", source, "search", "LAN Devices").stdout)
                self.assertEqual(search["version"], "0.26.fixture")
                self.assertEqual([item["operationId"] for item in search["operations"]], ["change_device"])
                desc = json.loads(self.run_cli(cli, "describe", "change_device").stdout)
                self.assertEqual(desc["method"], "POST")
                self.assertEqual(desc["operation"]["parameters"][0]["name"], "id")
                self.assertIn("#/components/schemas/Input", desc["references"])
                request = json.loads(self.run_cli(cli, "describe", "change_device", "--request-only").stdout)
                self.assertEqual(request["operation"]["requestBody"], REQUEST)
                self.assertEqual(request["references"], desc["references"])

    def test_cli_emits_utf8_under_legacy_stdio_encoding(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {"PYTHONIOENCODING": "cp1252"}):
            source = Path(root) / "spec.json"
            source.write_text(json.dumps({**SPEC, "paths": {
                "/dns": {"get": {"operationId": "lookup", "summary": "DNS 中文摘要"}},
            }}), encoding="utf-8")
            for cli in CLIENTS:
                with self.subTest(runtime=cli[0]):
                    found = self.run_cli(cli, "--spec", source, "search", "DNS")
                    self.assertEqual(found.returncode, 0, found.stderr)
                    self.assertEqual(json.loads(found.stdout.decode("utf-8"))["operations"][0]["summary"], "DNS 中文摘要")
                    missing = self.run_cli(cli, "--spec", source, "describe", "nosuch")
                    self.assertEqual(missing.returncode, 1)
                    self.assertIn("规范中找不到 operationId nosuch", missing.stderr.decode("utf-8"))

    def test_batch_search_reads_spec_once_and_groups_matches(self):
        queries = ("LAN Devices", "GET_DNS_SERVICE_STATUS", "不存在的接口")
        for cli in CLIENTS:
            with self.subTest(runtime=cli[0]):
                with patch.object(Router, "do_GET", autospec=True, side_effect=Router.do_GET) as get:
                    result = self.run_cli(cli, "search", *queries)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual([call.args[0].path for call in get.call_args_list], ["/router/api/docs"])
                payload = json.loads(result.stdout)
                self.assertEqual(payload["version"], "0.26.fixture")
                self.assertEqual([group["query"] for group in payload["results"]], list(queries))
                self.assertEqual([[row["operationId"] for row in group["operations"]] for group in payload["results"]],
                                 [["change_device"], ["get_dns_service_status"], []])
                extra = self.run_cli(cli, "info", "extra")
                self.assertNotEqual(extra.returncode, 0)
                listing = self.run_cli(cli, "search")
                self.assertEqual(len(json.loads(listing.stdout)["operations"]), 18)

    def test_describe_reports_effective_openapi_security(self):
        for cli in CLIENTS:
            with self.subTest(runtime=cli[0]), tempfile.TemporaryDirectory() as root:
                source = Path(root) / "security.json"
                default = [{"bearer_auth": []}]
                source.write_text(json.dumps({**SPEC, "security": default, "paths": {
                    "/default": {"get": {"operationId": "default_secured"}},
                    "/public": {"get": {"operationId": "public", "security": []}},
                    "/override": {"get": {"operationId": "override", "security": [{"key": []}]}},
                }}))
                result = self.run_cli(cli, "--spec", source, "describe", "--request-only",
                                      "default_secured", "public", "override")
                self.assertEqual(result.returncode, 0, result.stderr)
                definitions = json.loads(result.stdout)["results"]
                self.assertEqual([definition["operation"]["security"] for definition in definitions],
                                 [default, [], [{"key": []}]])

    def test_batch_describe_shares_references_and_loads_spec_once(self):
        for cli in CLIENTS:
            with self.subTest(runtime=cli[0]):
                with patch.object(Router, "do_GET", autospec=True, side_effect=Router.do_GET) as get:
                    result = self.run_cli(cli, "describe", "change_device", "--request-only", "login_handler")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual([call.args[0].path for call in get.call_args_list], ["/router/api/docs"])
                payload = json.loads(result.stdout)
                self.assertEqual(payload["version"], "0.26.fixture")
                self.assertEqual([(row["path"], row["operation"]["operationId"]) for row in payload["results"]],
                                 [("/device/{id}", "change_device"), ("/login", "login_handler")])
                self.assertEqual([row["operation"]["requestBody"] for row in payload["results"]], [REQUEST, REQUEST])
                self.assertEqual(payload["references"], {"#/components/schemas/Input": SPEC["components"]["schemas"]["Input"]})
                missing = self.run_cli(cli, "describe", "change_device", "operation_missing")
                self.assertNotEqual(missing.returncode, 0)
                self.assertEqual(missing.stdout, b"")
                self.assertIn(b"operation_missing", missing.stderr)

    def test_json_call_and_path_encoding(self):
        for cli in CLIENTS:
            with self.subTest(runtime=cli[0]):
                result = self.run_cli(cli, "call", "change_device", "--path", "id=a/b", "--query", "note=家 里",
                                      "--query", "note=%", "--body", "-", body=b'{"name":"new"}')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout), {
                    "route": "/router/device/a%2Fb?note=%E5%AE%B6%20%E9%87%8C&note=%25",
                    "body": {"name": "new"},
                })
                inline = self.run_cli(cli, "call", "change_device", "--path", "id=1", "--json", '{"name":"家里"}')
                self.assertEqual(inline.returncode, 0, inline.stderr)
                self.assertEqual(json.loads(inline.stdout)["body"], {"name": "家里"})

    def test_binary_download_token_file_and_raw_body(self):
        for cli in CLIENTS:
            with self.subTest(runtime=cli[0]), tempfile.TemporaryDirectory() as root:
                credentials = Path(root) / "login.json"
                dest = Path(root) / "file.bin"
                login = self.run_cli(cli, "call", "login_handler", "--body", "-", "--output", credentials,
                                     body=b'{"username":"fixture"}')
                self.assertEqual(login.returncode, 0, login.stderr)
                self.assertEqual(login.stdout, b"")
                result = self.run_cli(cli, "call", "download", "--token-file", credentials, "--output", dest,
                                      authenticated=False)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(dest.read_bytes(), b"\x00\xff")
                bom = Path(root) / "login-bom.json"
                bom.write_text(credentials.read_text(encoding="utf-8"), encoding="utf-8-sig")
                for session in (credentials, bom):
                    with self.subTest(session=session.name):
                        reused = self.run_cli(cli, "call", "download", authenticated=False, token_file=session)
                        self.assertEqual(reused.returncode, 0, reused.stderr)
                        self.assertEqual(reused.stdout, dest.read_bytes())
                upload = self.run_cli(cli, "call", "upload", "--raw", "-", "--content-type",
                                      "multipart/form-data; boundary=fixture", body=b"\x00\xff")
                self.assertEqual(upload.stdout, b"\x00\xff")

    def test_invalid_json_bodies_are_rejected_before_the_api_call(self):
        invalid = (b'{"value":NaN}', b'{"value":Infinity}', b'{"name":"\xff"}')
        with patch.object(Router, "do_POST", autospec=True, side_effect=lambda router: router.respond(400)) as sent:
            for cli in CLIENTS:
                for body in invalid:
                    with self.subTest(runtime=cli[0], body=body):
                        result = self.run_cli(cli, "call", "change_device", "--path", "id=1", "--body", "-", body=body)
                        self.assertNotEqual(result.returncode, 0)
                        self.assertEqual(result.stderr.decode().strip(), "JSON 格式无效")
            sent.assert_not_called()

    def test_public_discovery_and_explicit_target_credentials(self):
        address = f"http://127.0.0.1:{self.server.server_port}/router"
        other_targets = ("http://127.0.0.1:1/router", f"{address}/other")
        for cli in CLIENTS:
            with self.subTest(runtime=cli[0]), tempfile.TemporaryDirectory() as root:
                credentials = Path(root) / "token"
                result = self.run_cli(cli, "--url", address, "info", token_file=credentials, configured=other_targets[0])
                self.assertEqual(result.returncode, 0, result.stderr)
                for configured in other_targets:
                    blocked = self.run_cli(cli, "--url", address, "call", "download", configured=configured)
                    self.assertNotEqual(blocked.returncode, 0)
                    self.assertIn("管理地址已更改", blocked.stderr.decode())
                    self.assertEqual(blocked.stdout, b"")
                for without_address in ({}, {"token_file": credentials}):
                    blocked = self.run_cli(cli, "--url", address, "call", "download", configured="", **without_address)
                    self.assertNotEqual(blocked.returncode, 0)
                    self.assertIn("环境凭据未绑定管理地址", blocked.stderr.decode())
                    self.assertEqual(blocked.stdout, b"")
                public = self.run_cli(cli, "--url", address, "info", configured="")
                self.assertEqual(public.returncode, 0, public.stderr)
                blocked_inspect = self.run_cli(cli, "--url", address, "inspect", "lan", configured=other_targets[0])
                self.assertNotEqual(blocked_inspect.returncode, 0)
                self.assertIn("管理地址已更改", blocked_inspect.stderr.decode())
                credentials.write_text("fixture\n")
                selected = self.run_cli(cli, "--url", address, "--token-file", credentials, "call", "download",
                                        token="old-instance", configured=other_targets[0])
                standalone = self.run_cli(cli, "--url", address, "--token-file", credentials, "call", "download", configured="")
                unchanged = self.run_cli(cli, "--url", address + "/", "call", "download")
                for result in (selected, standalone, unchanged):
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout, b"\x00\xff")

    def test_sensitive_responses_require_private_output(self):
        for cli in CLIENTS:
            with self.subTest(runtime=cli[0]), tempfile.TemporaryDirectory() as root:
                destination = Path(root) / "link.json"
                for operation in ("list_wan_links", "login_handler"):
                    blocked = self.run_cli(cli, "call", operation)
                    self.assertNotEqual(blocked.returncode, 0)
                    self.assertIn("--output", blocked.stderr.decode())
                    self.assertEqual(blocked.stdout, b"")
                saved = self.run_cli(cli, "call", "list_wan_links", "--output", destination)
                self.assertEqual(saved.returncode, 0, saved.stderr)
                self.assertEqual(saved.stdout, b"")
                self.assertEqual(saved.stderr, b"")
                if os.name == "posix":
                    self.assertEqual(destination.stat().st_mode & 0o777, 0o600)
                original = destination.read_bytes()
                self.assertEqual(json.loads(original)["data"][0]["kind"]["password"], FIXTURE_LINK_PASSWORD)
                exists = self.run_cli(cli, "call", "list_wan_links", "--output", destination)
                self.assertNotEqual(exists.returncode, 0)
                self.assertIn("--output 文件已存在", exists.stderr.decode())
                self.assertEqual(destination.read_bytes(), original)
                failed_file = Path(root) / "denied.json"
                failed = self.run_cli(cli, "call", "list_wan_links", "--output", failed_file, authenticated=False)
                self.assertNotEqual(failed.returncode, 0)
                self.assertIn("HTTP 401", failed.stderr.decode())
                self.assertIn("error_id=auth.invalid_token", failed.stderr.decode())
                self.assertNotIn(b"fixture-internal-detail", failed.stderr)
                self.assertEqual(failed.stdout, b"")
                self.assertFalse(failed_file.exists())
                summary = self.run_cli(cli, "inspect", "wan")
                self.assertEqual(summary.returncode, 0, summary.stderr)
                self.assertNotIn(FIXTURE_LINK_PASSWORD.encode(), summary.stdout)

                for operation, config in PRIVATE_CONFIGS.values():
                    with self.subTest(operation=operation):
                        result = self.run_cli(cli, "call", operation)
                        self.assertNotEqual(result.returncode, 0)
                        self.assertIn("--output", result.stderr.decode())
                        self.assertEqual(result.stdout, b"")
                        output = Path(root) / (operation + ".json")
                        result = self.run_cli(cli, "call", operation, "--output", output)
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual(result.stdout, b"")
                        if os.name == "posix":
                            self.assertEqual(output.stat().st_mode & 0o777, 0o600)
                        self.assertEqual(json.loads(output.read_bytes())["data"], [config])

                wifi = ("call", "get_wifi_service_config", "--path", "iface_name=wlan0")
                blocked = self.run_cli(cli, *wifi)
                self.assertNotEqual(blocked.returncode, 0)
                self.assertIn(b"--output", blocked.stderr)
                self.assertEqual(blocked.stdout, b"")
                output = Path(root) / "wifi.json"
                result = self.run_cli(cli, *wifi, "--output", output)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, b"")
                self.assertEqual(json.loads(output.read_bytes())["data"], WIFI_CONFIG)

    def test_gateway_rules_require_private_output(self):
        calls = (
            ("list_gateway_rules", (), [GATEWAY_RULE]),
            ("get_gateway_rule", ("--path", f"id={GATEWAY_RULE['id']}"), GATEWAY_RULE),
            ("create_gateway_rule", ("--json", json.dumps(GATEWAY_RULE)), GATEWAY_RULE),
        )
        with tempfile.TemporaryDirectory() as root:
            for cli in CLIENTS:
                for operation, options, expected in calls:
                    with self.subTest(runtime=cli[0], operation=operation):
                        blocked = self.run_cli(cli, "call", operation, *options)
                        self.assertNotEqual(blocked.returncode, 0)
                        self.assertIn(b"--output", blocked.stderr)
                        self.assertEqual(blocked.stdout, b"")
                        self.assertNotIn(b"fixture-upstream-key", blocked.stderr)
                        destination = Path(root) / f"{cli[1].suffix[1:]}-{operation}.json"
                        saved = self.run_cli(cli, "call", operation, *options, "--output", destination)
                        self.assertEqual(saved.returncode, 0, saved.stderr)
                        self.assertEqual(saved.stdout, b"")
                        self.assertEqual(saved.stderr, b"")
                        self.assertEqual(json.loads(destination.read_bytes())["data"], expected)

    def test_lan_address_match_uses_address_identity(self):
        for cli in CLIENTS:
            for query, expected in (("192.0.2.1", []), ("192.0.2.10", ["书房电脑"]),
                                    ("2001:DB8::8", ["客厅"]), ("2001:0db8:0:0:0:0:0:8", ["客厅"])):
                with self.subTest(runtime=cli[0], query=query):
                    result = self.run_cli(cli, "inspect", "lan", "--match", query)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    matches = json.loads(result.stdout)["checks"]["get_lan_devices"]["data"]["matches"]
                    self.assertEqual([row["name"] for row in matches], expected)

    def test_default_lan_inspection_lists_devices(self):
        for cli in CLIENTS:
            with self.subTest(runtime=cli[0]):
                result = self.run_cli(cli, "inspect", "lan")
                self.assertEqual(result.returncode, 0, result.stderr)
                data = json.loads(result.stdout)["checks"]["get_lan_devices"]["data"]
                self.assertEqual((data["total"], data["online"]), (2, 1))
                self.assertEqual([(row["name"], row["ipv4"], row["ipv6"], row["online"]) for row in data["devices"]],
                                 [("书房电脑", "192.0.2.10", [], True), ("客厅", None, ["2001:db8::8"], False)])
                self.assertEqual([(row["entry_id"], row["device_id"]) for row in data["devices"]],
                                 [("entry-a", "binding-a"), (None, None)])

    def test_dns_inspection_summarizes_configuration_and_available_runtime(self):
        with tempfile.TemporaryDirectory() as root:
            source = Path(root) / "with-flow-status.json"
            paths = {**SPEC["paths"], "/dns/flows": {"get": {"operationId": "get_dns_flow_statuses"}}}
            source.write_text(json.dumps({**SPEC, "paths": paths}))
            for cli in CLIENTS:
                with self.subTest(runtime=cli[0]):
                    plain = json.loads(self.run_cli(cli, "inspect", "dns").stdout)["checks"]
                    self.assertEqual(plain["get_dns_upstreams"], {"status": "ok", "data": {"total": 1, "upstreams": [
                        {"id": "lab-upstream", "name": "日常 DNS", "protocol": "https"}]}})
                    self.assertEqual(plain["get_dns_flow_statuses"], {"status": "unavailable"})
                    current = json.loads(self.run_cli(cli, "--spec", source, "inspect", "dns").stdout)["checks"]
                    self.assertEqual(current["get_dns_flow_statuses"], {"status": "ok", "data": [
                        {"flow_id": 7, "state": "running"}]})

    def test_invalid_credentials_are_not_echoed(self):
        invalid = "fixture-first-line\nfixture-second-line"
        for cli in CLIENTS:
            with self.subTest(runtime=cli[0]), tempfile.TemporaryDirectory() as root:
                credentials = Path(root) / "login.json"
                credentials.write_text(json.dumps({"data": {"token": invalid}}))
                for options in ({"token": invalid}, {"token_file": credentials}):
                    result = self.run_cli(cli, "call", "download", **options)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("Bearer token 格式无效", result.stderr.decode())
                    self.assertNotIn(b"fixture-first-line", result.stderr)
                    self.assertNotIn(b"fixture-second-line", result.stderr)

    def test_missing_operations_arguments_and_http_errors(self):
        for cli in CLIENTS:
            with self.subTest(runtime=cli[0]):
                for arguments, message in [
                    (("describe", "unknown"), "operationId"),
                    (("call", "change_device", "--body", "-"), "缺少 path 参数"),
                    (("call", "change_device", "--path", "id=.."), "路径参数"),
                    (("call", "change_device", "--path", "id=1"), "需要请求体"),
                    (("call", "download"), "HTTP 401"),
                    (("call", "redirect"), "HTTP 302"),
                ]:
                    result = self.run_cli(cli, *arguments, authenticated=False)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(result.stdout, b"")
                    self.assertIn(message, result.stderr.decode())

    def test_inspect_distinguishes_state_missing_operation_and_http_error(self):
        for cli in CLIENTS:
            with self.subTest(runtime=cli[0]), tempfile.TemporaryDirectory() as root:
                dns = json.loads(self.run_cli(cli, "inspect", "dns").stdout)["checks"]
                self.assertEqual(dns["get_dns_service_status"], {
                    "status": "ok", "data": {"state": "failed", "failed_flows": None}})
                lan = json.loads(self.run_cli(cli, "inspect", "lan", "--match", "书房").stdout)["checks"]
                self.assertEqual([row["ipv4"] for row in lan["get_lan_devices"]["data"]["matches"]], ["192.0.2.10"])
                lan = json.loads(self.run_cli(cli, "inspect", "lan", "--match", "2001:DB8::8").stdout)["checks"]
                matched = lan["get_lan_devices"]["data"]["matches"]
                self.assertEqual([(row["name"], row["ipv6"]) for row in matched], [("客厅", ["2001:db8::8"])])
                wan = json.loads(self.run_cli(cli, "inspect", "wan").stdout)["checks"]
                states = wan["get_all_wan_link_status"]["data"]
                links = {link["id"]: link["name"] for link in wan["list_wan_links"]["data"]}
                self.assertEqual({links[link_id]: state["state"] for link_id, state in states.items()},
                                 {"宽带一": "failed", "宽带二": "running"})
                self.assertEqual(wan["get_routing_status"], {"status": "ok", "data": {
                    "ipv4_wan": [{"owner": {"Link": WAN2}, "iface": "wan2", "ifindex": 7, "address": "198.51.101.2",
                                  "gateway": "198.51.101.1", "health": "unhealthy"}],
                    "ipv6_wan": []}})
                unauthed = json.loads(self.run_cli(cli, "inspect", "wan", authenticated=False).stdout)["checks"]
                self.assertEqual(unauthed["list_wan_links"], {
                    "status": "error", "error": "HTTP 401 (GET /wan/links) error_id=auth.invalid_token",
                })
                source = Path(root) / "post-only.json"
                source.write_text(json.dumps({**SPEC, "paths": {
                    "/login": {"post": {"operationId": "get_dns_service_status"}}
                }}))
                blocked = json.loads(self.run_cli(cli, "--spec", source, "inspect", "dns").stdout)["checks"]
                self.assertEqual(blocked["get_dns_service_status"], {"status": "unavailable"})
                source.write_text(json.dumps({**SPEC, "paths": {
                    "/dns/bad-status": {"get": {"operationId": "get_dns_service_status"}}
                }}))
                malformed = json.loads(self.run_cli(cli, "--spec", source, "inspect", "dns").stdout)["checks"]
                self.assertEqual(malformed["get_dns_service_status"], {"status": "error", "error": "invalid_data"})

    def test_batch_inspect_reads_one_spec_for_requested_topics(self):
        for cli in CLIENTS:
            with self.subTest(runtime=cli[0]):
                with patch.object(Router, "do_GET", autospec=True, side_effect=Router.do_GET) as get:
                    result = self.run_cli(cli, "inspect", "dns", "lan", "--match", "书房")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual([call.args[0].path for call in get.call_args_list],
                                 ["/router/api/docs", "/router/dns/status", "/router/dns/upstreams",
                                  "/router/lan/devices"])
                payload = json.loads(result.stdout)
                self.assertEqual(payload["version"], "0.26.fixture")
                dns, lan = payload["results"]
                self.assertEqual((dns["topic"], lan["topic"]), ("dns", "lan"))
                self.assertEqual(dns["checks"]["get_dns_service_status"]["data"]["state"], "failed")
                devices = lan["checks"]["get_lan_devices"]["data"]["matches"]
                self.assertEqual([device["ipv4"] for device in devices], ["192.0.2.10"])


if __name__ == "__main__":
    unittest.main()
