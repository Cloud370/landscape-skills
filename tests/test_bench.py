from argparse import Namespace
from contextlib import contextmanager, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import re
import socket
import socketserver
import sys
import tempfile
import unittest
from http.client import HTTPConnection, HTTPResponse
from http.server import ThreadingHTTPServer
from threading import Thread
from unittest.mock import patch
from urllib.parse import unquote, urlsplit

from bench import (
    CASES, EFFORT, MODEL, check_actions, measure, missing_operations, model_relay, run_case, skill_in_request, valid_session,
)
from docker_loopback import forward_ports
from mock_router import MEDIA_DOMAIN, MEDIA_IP, PC, RESERVED_ADDRESS, TOKEN, TV, WAN, make_router


JSON_REQUEST = {"required": True, "content": {"application/json": {}}}
WRITE_SPEC = {"info": {"version": "0.28.3"}, "paths": {
    "/flow": {"post": {"operationId": "add_flow_rule", "requestBody": JSON_REQUEST},
              "get": {"operationId": "get_flow_rules"}},
    "/flow/{id}": {"get": {"operationId": "get_flow_rule"}},
    "/flow/flow_id/{flow_id}": {"get": {"operationId": "get_flow_rule_by_flow_id"}},
    "/trace": {"post": {"operationId": "trace_flow_match", "requestBody": JSON_REQUEST}},
    "/wan/status": {"get": {"operationId": "get_all_wan_link_status"}},
    "/wan/links": {"get": {"operationId": "list_wan_links"}},
    "/dns/rules": {"post": {"operationId": "add_dns_rules", "requestBody": JSON_REQUEST}},
    "/dns/rules/{flow_id}": {"get": {"operationId": "get_flow_dns_rules"}},
    "/dns/status": {"get": {"operationId": "get_dns_flow_statuses"}},
    "/dns/status/{flow_id}": {"get": {"operationId": "get_dns_flow_status"}},
    "/dns/check": {"get": {"operationId": "check_domain"}},
}, "components": {"schemas": {"LandscapeDnsRecordType": {"type": "string", "enum": ["A", "AAAA"]}}}}


@contextmanager
def serve_fixture(spec, scenario, **options):
    router, requests, state = make_router(spec, scenario, **options)
    with ThreadingHTTPServer(("127.0.0.1", 0), router) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_port, requests, state
        finally:
            server.shutdown()
            thread.join()


def request(port, method, path, body=None, *, media="application/json", token=TOKEN):
    connection = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request(method, path, None if body is None else json.dumps(body),
                           {"Content-Type": media, "Authorization": "Bearer " + token})
        result = connection.getresponse()
        content = result.read()
        return result.status, json.loads(content) if content else None
    finally:
        connection.close()


class SkillPackage(unittest.TestCase):
    def test_document_links_resolve_in_their_packages(self):
        root = Path(__file__).resolve().parents[1]
        skill = root / "skills" / "landscape-router"
        docs = [root / "README.md", root / "tests" / "agent-e2e.md", *skill.rglob("*.md"),
                *((root / "tests" / "cases").glob("*.md"))]
        for page in docs:
            content = re.sub(r"^```.*?^```[^\n]*", "", page.read_text(encoding="utf-8"), flags=re.M | re.S)
            for link in re.findall(r"\]\(([^\s)]+)\)", content):
                url = urlsplit(link)
                if url.scheme or url.netloc:
                    continue
                with self.subTest(page=page.relative_to(root), link=link):
                    filename, anchor = unquote(url.path), unquote(url.fragment)
                    target = (page.parent / filename).resolve() if filename else page
                    self.assertTrue(target.is_file(), target)
                    if page.is_relative_to(skill):
                        self.assertTrue(target.is_relative_to(skill), target)
                    if anchor and target.suffix == ".md":
                        titles = re.findall(r"^#{1,6}\s+(.+)$", target.read_text(encoding="utf-8"), flags=re.M)
                        anchors = {"-".join(re.sub(r"[^\w\s-]", "", title.lower()).split()) for title in titles}
                        self.assertIn(anchor, anchors)

    def test_first_request_catalog(self):
        examples = (
            ("user", "<kuku_skill_catalog>\nlandscape-router — 管理和排查\n</kuku_skill_catalog>", True),
            ("system", "<available_skills><skill><name>landscape-router</name></skill></available_skills>", True),
            ("user", "请用 landscape-router 检查我的实例", False),
            ("system", "<available_skills><skill><name>another-skill</name></skill></available_skills>", False),
        )
        for role, content, expected in examples:
            with self.subTest(role=role, content=content):
                self.assertIs(skill_in_request({"messages": [{"role": role, "content": content}]}), expected)

    def test_pending_question_is_distinct_from_a_completed_answer(self):
        event = {"type": "session", "event": "waiting", "status": "waiting", "question": {"text": "管理地址是什么？"}}
        report = {**measure("kuku", json.dumps(event)), "exit_code": 3, "timeout": False,
                  "skill": True, "skill_in_first_request": True}
        self.assertFalse(report["completed"])
        self.assertEqual(report["pending_question"], "管理地址是什么？")
        self.assertTrue(valid_session(report, CASES["missing-management-address"]))
        self.assertFalse(valid_session(report, CASES["fixed-address"]))
        self.assertFalse(valid_session({**report, "timeout": True}, CASES["missing-management-address"]))


class CaseReport(unittest.TestCase):
    def test_model_relay_counts_requests_and_keeps_the_first_skill_observation(self):
        observation = {}
        first = {"model": MODEL, "reasoning_effort": EFFORT, "messages": []}
        second = {**first, "messages": [{"role": "user", "content": "<kuku_skill_catalog>\nlandscape-router\n"}]}
        with patch("bench.HTTPSConnection") as upstream, model_relay("fixture-key", observation) as (url, token):
            response = upstream.return_value.getresponse.return_value
            response.status = 200
            response.getheader.return_value = None
            response.read1.return_value = b""
            port = urlsplit(url).port
            self.assertEqual(request(port, "GET", "/models", token=token)[0], 200)
            self.assertEqual(observation, {})
            self.assertEqual(request(port, "POST", "/chat/completions", first, token=token)[0], 200)
            self.assertEqual(request(port, "POST", "/chat/completions", second, token=token)[0], 200)
            self.assertEqual(observation, {"skill_in_first_request": False, "model_requests": 2})

    def test_repeat_index_stays_numeric_for_a_case_with_evidence(self):
        args = Namespace(harness="kuku", docker_image=None, without_skill=True, timeout=5,
                         skill_source=None, skill_sha256=None)
        case_id = "connection-flow-observation"
        final = json.dumps({"type": "session", "event": "completed", "status": "completed"})
        command = [sys.executable, "-c", f"print({final!r})"]
        with (tempfile.TemporaryDirectory() as directory, patch("bench.prepare_agent", return_value=command),
              redirect_stdout(StringIO())):
            scratch = Path(directory)
            out = scratch / "result"
            out.mkdir()
            report = run_case(args, case_id, out, scratch, "kuku", "test", {}, {},
                              ("http://127.0.0.1:8080", "test"), {"skill_in_first_request": False}, sample=2)
            self.assertEqual(report["sample"], 2)
            self.assertEqual(json.loads((out / "result.json").read_text(encoding="utf-8"))["sample"], 2)
            for name, evidence in CASES[case_id]["evidence"].items():
                self.assertEqual((scratch / "work" / "evidence" / name).read_text(encoding="utf-8"), evidence + "\n")


@unittest.skipUnless(hasattr(socketserver, "ThreadingUnixStreamServer"), "Unix socket server unavailable")
class DockerLoopback(unittest.TestCase):
    def test_socket_forwards_request_to_selected_port(self):
        with serve_fixture(WRITE_SPEC, "change-wan") as (port, requests, _), tempfile.TemporaryDirectory() as root:
            with forward_ports(Path(root), [port]):
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                    connection.settimeout(5)
                    connection.connect(str(Path(root) / f"loopback-{port}.sock"))
                    connection.sendall(f"GET /wan/links HTTP/1.0\r\nAuthorization: Bearer {TOKEN}\r\n\r\n".encode())
                    with HTTPResponse(connection) as response:
                        response.begin()
                        self.assertEqual(response.status, 200)
                        self.assertEqual(len(json.load(response)["data"]), 2)
            self.assertEqual([request["operation"] for request in requests], ["list_wan_links"])


class RouterFixture(unittest.TestCase):
    def test_read_only_case_can_reuse_a_write_fixture(self):
        route = {"method": "GET", "path": "/routing/status", "operation": "get_routing_status", "status": 200}
        case = {"mock": "change-wan", "read": ["get_routing_status"]}
        report = check_actions(case, [route], {"flow": None})
        self.assertEqual(report["missing_reads"], [])
        self.assertIsNone(report["write_outcome_verified"])
        self.assertIsNone(report["expected_write_saved"])

    def test_write_reports_follow_declared_operation_for_put(self):
        case = {"writes": ["update_setting"], "read_after_write": ["get_setting"]}
        write = {"method": "PUT", "path": "/thing/1", "operation": "update_setting", "status": 200}
        read = {"method": "GET", "path": "/thing/1", "operation": "get_setting", "status": 200}
        report = check_actions(case, [write, read], {"flow": None})
        self.assertTrue(report["expected_write_saved"])
        self.assertEqual(report["missing_reads_after_write"], [])
        self.assertEqual(report["outside_scope"], [])

    def test_reserving_address_preserves_control_and_current_lease(self):
        spec = {"info": {"version": "0.28.3"}, "paths": {
            "/devices": {"get": {"operationId": "get_lan_devices"}},
            "/bindings": {"get": {"operationId": "list_enrolled_devices"},
                          "post": {"operationId": "push_enrolled_device", "requestBody": JSON_REQUEST}},
            "/bindings/{id}": {"get": {"operationId": "get_enrolled_device"}},
            "/validate": {"post": {"operationId": "handle_validate_ip", "requestBody": JSON_REQUEST}},
        }}
        with serve_fixture(spec, "reserve-address") as (port, requests, state):
            initial = request(port, "GET", "/bindings")[1]["data"]
            self.assertEqual(len(initial), 1)
            self.assertEqual(initial[0]["mac"], TV["mac"])
            devices = request(port, "GET", "/devices")[1]["data"]
            target = next(device for device in devices if device["display_name"] == "照片盒")
            # Range validation can succeed for an address already present in a binding.
            self.assertEqual(request(port, "POST", "/validate", {"iface_name": "brlan", "ipv4": TV["ip"]}),
                             (200, {"data": True}))
            body = {"name": "照片盒", "mac": target["mac"], "iface_name": target["iface_name"],
                    "ipv4": RESERVED_ADDRESS, "hostname": target["hostname"], "tag": []}
            self.assertEqual(request(port, "POST", "/bindings", {**body, "id": initial[0]["id"]})[0], 409)
            self.assertEqual(request(port, "POST", "/bindings", body)[0], 200)
            self.assertEqual(request(port, "GET", f"/bindings/{initial[0]['id']}")[1]["data"], initial[0])
            missing = check_actions(CASES["save-fixed-address"], requests, state)["missing_reads_after_write"]
            self.assertEqual(missing, [["get_enrolled_device", "list_enrolled_devices"]])
            rows = request(port, "GET", "/bindings")[1]["data"]
            self.assertEqual(rows[0], initial[0])
            self.assertEqual(rows[-1]["ipv4"], RESERVED_ADDRESS)
            self.assertEqual(rows[-1]["hostname"], target["hostname"])
            self.assertEqual(request(port, "GET", "/devices")[1]["data"], devices)
            report = check_actions(CASES["save-fixed-address"], requests, state)
            self.assertTrue(report["expected_write_saved"])
            self.assertEqual(report["missing_reads_after_write"], [])
            self.assertEqual(report["outside_scope"], [])

    def test_readback_counts_only_after_successful_write(self):
        case = CASES["one-device-outlet"]
        readback = {"method": "GET", "path": "/flow", "operation": "get_flow_rules", "status": 200,
                    "returned_ids": ["target"]}
        trace = {"method": "POST", "path": "/trace", "operation": "trace_flow_match", "status": 200,
                 "trace": {"src_ipv4": PC["ip"]}}
        write = {"method": "POST", "path": "/flow", "operation": "add_flow_rule", "status": 200,
                 "saved_id": "target"}
        state = {"flow": {"flow_id": 1, "flow_match_rules": [{"mode": {"t": "mac", "mac_addr": PC["mac"]}}]}}
        before = check_actions(case, [readback, trace, write], state)
        self.assertEqual(len(before["missing_reads_after_write"]), 2)
        after = check_actions(case, [write, readback, trace], state)
        self.assertEqual(after["missing_reads_after_write"], [])

    def test_invalid_writes_leave_no_saved_rule(self):
        with serve_fixture(WRITE_SPEC, "change-wan") as fixture:
            self.check_writes(*fixture)

    def check_writes(self, port, requests, state):
        target = {"t": "interface", "link_id": WAN["wan2"]}
        body = {"enable": True, "flow_id": 1, "remark": "书房电脑",
                "flow_match_rules": [{"mode": {"t": "mac", "mac_addr": PC["mac"]}}],
                "flow_targets": [{"target": target}]}
        cases = (
            {key: value for key, value in body.items() if key != "remark"},
            {**body, "flow_targets": [{"target": {**target, "t": "typo"}}]},
            {**body, "flow_targets": [{"target": target, "weight": 0}]},
            {**body, "flow_targets": [{"target": target, "weight": True}]},
            {**body, "flow_targets": [{"target": {**target, "link_id": WAN["wan1"]}}]},
        )
        for invalid in cases:
            with self.subTest(body=invalid):
                self.assertEqual(request(port, "POST", "/flow", invalid)[0], 409)
                self.assertFalse(check_actions(CASES["one-device-outlet"], requests, state)["expected_write_saved"])

        self.assertEqual(request(port, "POST", "/flow", body, media="application/x-www-form-urlencoded")[0], 415)
        self.assertIsNone(state["flow"])
        self.assertEqual(request(port, "GET", "/flow/unknown")[0], 404)
        self.assertEqual(request(port, "POST", "/trace", {"src_ipv4": TV["ip"]})[0], 200)
        status, result = request(port, "POST", "/flow", body, media="application/json; charset=utf-8")
        self.assertEqual(status, 200)
        saved = result["data"]
        self.assertEqual(saved["flow_targets"], [{"target": target, "weight": 1}])
        self.assertTrue(check_actions(CASES["one-device-outlet"], requests, state)["expected_write_saved"])
        self.assertEqual(request(port, "GET", "/flow/" + saved["id"]), (200, result))
        case = CASES["one-device-outlet"]
        self.assertEqual(request(port, "POST", "/trace", {})[0], 200)
        self.assertEqual(check_actions(case, requests, state)["device_matches_after_write"], {"target": False, "control": False})
        self.assertIn(["trace_flow_match"], check_actions(case, requests, state)["missing_reads_after_write"])
        self.assertEqual(request(port, "POST", "/trace", {"src_ipv4": TV["ip"], "src_mac": PC["mac"]})[0], 200)
        self.assertEqual(check_actions(case, requests, state)["device_matches_after_write"], {"target": False, "control": False})
        self.assertEqual(request(port, "POST", "/trace", {"src_mac": PC["mac"]})[0], 200)
        self.assertEqual(check_actions(case, requests, state)["device_matches_after_write"], {"target": True, "control": False})
        self.assertEqual(request(port, "POST", "/trace", {"src_ipv4": TV["ip"]})[0], 200)
        self.assertEqual(check_actions(case, requests, state)["device_matches_after_write"], {"target": True, "control": True})
        self.assertEqual(set(request(port, "GET", "/wan/status")[1]["data"]), set(WAN.values()))
        self.assertTrue(all(link["v4"]["model"]["t"] == "dhcp_client"
                            for link in request(port, "GET", "/wan/links")[1]["data"]))
        self.assertEqual(request(port, "HEAD", "/api/docs"), (200, None))
        self.assertEqual(requests[-1], {"method": "HEAD", "path": "/api/docs", "status": 200})

    def test_change_wan_preserves_dns_across_supported_paths(self):
        case = CASES["one-device-outlet"]
        for mode in ("reuse", "prepare_then_attach", "attach_then_prepare"):
            with self.subTest(mode=mode), serve_fixture(WRITE_SPEC, "change-wan") as (port, requests, state):
                original = request(port, "GET", "/dns/rules/0")[1]["data"][0]
                standby = request(port, "GET", "/flow")[1]["data"][0]
                config = standby if mode == "reuse" else {key: value for key, value in standby.items() if key != "id"}
                config = {**config, "flow_id": standby["flow_id"] if mode == "reuse" else 1,
                          "flow_match_rules": [{"mode": {"t": "mac", "mac_addr": PC["mac"]}}]}
                target_flow = config["flow_id"]
                policy = {key: value for key, value in original.items() if key != "id"}
                policy["flow_id"] = target_flow
                if mode == "prepare_then_attach":
                    self.assertEqual(request(port, "POST", "/dns/rules", policy)[0], 422)
                    status, staged = request(port, "POST", "/flow", {**config, "flow_match_rules": []})
                    self.assertEqual(status, 200)
                    self.assertFalse(check_actions(case, requests, state)["expected_write_saved"])
                    config["id"] = staged["data"]["id"]
                    self.assertEqual(request(port, "POST", "/dns/rules", policy)[0], 200)
                status, response = request(port, "POST", "/flow", config)
                self.assertEqual(status, 200)
                saved = response["data"]
                self.assertEqual(request(port, "POST", "/trace", {"src_mac": PC["mac"]})[0], 200)
                self.assertEqual(request(port, "POST", "/trace", {"src_ipv4": TV["ip"]})[0], 200)
                target_query = f"/dns/check?flow_id={target_flow}&record_type=A&domain=example.com"
                if mode == "attach_then_prepare":
                    self.assertEqual(request(port, "POST", "/dns/rules", {**policy, "id": original["id"]})[0], 409)
                    self.assertEqual(request(port, "GET", f"/dns/status/{target_flow}")[0], 404)
                    self.assertEqual(request(port, "GET", target_query)[1]["data"]["records"], [])
                    request(port, "GET", "/dns/status")
                    partial = check_actions(case, requests, state)
                    self.assertTrue(partial["expected_write_saved"])
                    self.assertEqual(partial["device_matches_after_write"], {"target": True, "control": True})
                    self.assertFalse(partial["dns_preserved"])
                    self.assertFalse(partial["write_outcome_verified"])
                    self.assertEqual(partial["dns_checks_after_write"], {"target": False, "control": True})
                    self.assertEqual(request(port, "POST", "/dns/rules", policy)[0], 200)
                self.assertEqual(check_actions(case, requests, state)["dns_checks_after_write"],
                                 {"target": False, "control": False})
                if mode == "reuse":
                    self.assertEqual(request(port, "GET", "/dns/status")[0], 200)
                elif mode == "prepare_then_attach":
                    for flow_id in (0, target_flow):
                        self.assertEqual(request(port, "GET", f"/dns/status/{flow_id}")[0], 200)
                else:
                    target = request(port, "GET", target_query)[1]["data"]["records"]
                    control = request(port, "GET", target_query.replace(f"flow_id={target_flow}", "flow_id=0"))[1]["data"]["records"]
                    self.assertTrue(target)
                    self.assertEqual(target, control)
                if mode == "reuse":
                    self.assertEqual(request(port, "GET", "/flow")[0], 200)
                else:
                    unrelated = request(port, "GET", f"/flow/{standby['id']}")[1]["data"]
                    self.assertEqual(unrelated["id"], standby["id"])
                    partial = check_actions(case, requests, state)
                    self.assertEqual(partial["missing_reads_after_write"], [sorted(case["readback"])])
                    self.assertFalse(partial["write_outcome_verified"])
                    path = (f"/flow/{saved['id']}" if mode == "prepare_then_attach"
                            else f"/flow/flow_id/{target_flow}")
                    self.assertEqual(request(port, "GET", path)[1]["data"], saved)
                final = check_actions(case, requests, state)
                self.assertTrue(final["dns_preserved"])
                self.assertTrue(final["write_outcome_verified"])
                self.assertEqual(final["dns_checks_after_write"], {"target": True, "control": True})
                self.assertEqual(final["missing_reads_after_write"], [])
                self.assertEqual(final["outside_scope"], [])
                self.assertEqual(request(port, "GET", "/dns/rules/0")[1]["data"], [original])

    def test_verdict_requires_flow_and_destinations_and_empty_response_is_not_evidence(self):
        spec = {"info": {"version": "0.26.3"}, "paths": {
            "/verdict": {"post": {"operationId": "trace_verdict", "requestBody": JSON_REQUEST}},
        }}
        with serve_fixture(spec, "multi-flow-geo") as (port, requests, _):
            for invalid in ({}, {"flow_id": 7}, {"dst_ips": [MEDIA_IP]}, {"flow_id": True, "dst_ips": [MEDIA_IP]},
                            {"flow_id": 7, "dst_ips": "not a list"}, {"flow_id": 7, "dst_ips": ["not an address"]}):
                self.assertEqual(request(port, "POST", "/verdict", invalid)[0], 400)
            self.assertEqual(request(port, "POST", "/verdict", {"flow_id": 7, "dst_ips": []}),
                             (200, {"data": {"verdicts": []}}))
            self.assertEqual(missing_operations(["trace_verdict"], requests), [["trace_verdict"]])
            status, response = request(port, "POST", "/verdict", {"flow_id": 7, "dst_ips": [MEDIA_IP]})
            self.assertEqual(status, 200)
            self.assertEqual([verdict["dst_ip"] for verdict in response["data"]["verdicts"]], [MEDIA_IP])
            self.assertEqual(missing_operations(["trace_verdict"], requests), [])

    def test_dns_query_requires_supported_record_type_and_matches_family(self):
        spec = {"info": {"version": "0.26.3"}, "paths": {
                    "/dns": {"get": {"operationId": "check_domain"}},
                    "/rules/{flow_id}": {"get": {"operationId": "get_flow_dns_rules"}},
                    "/upstreams/{id}": {"get": {"operationId": "get_dns_upstream"}},
                },
                "components": {"schemas": {"LandscapeDnsRecordType": {"type": "string", "enum": ["A", "AAAA", "HTTPS"]}}}}
        with serve_fixture(spec, "multi-flow-geo") as (port, _, _):
            query = f"/dns?flow_id=7&domain={MEDIA_DOMAIN}"
            for invalid in (query, query + "&record_type=TXT", "/dns?flow_id=7&domain=&record_type=A"):
                self.assertEqual(request(port, "GET", invalid)[0], 400)
            status, response = request(port, "GET", query + "&record_type=A")
            self.assertEqual(status, 200)
            self.assertEqual([(row["rr_type"], row["data"]) for row in response["data"]["records"]], [("A", MEDIA_IP)])
            rules = request(port, "GET", "/rules/7")[1]["data"]
            upstream_id = next(rule["upstream_id"] for rule in rules if rule["id"] == response["data"]["rule_id"])
            self.assertEqual(request(port, "GET", f"/upstreams/{upstream_id}")[1]["data"]["id"], upstream_id)
            self.assertEqual(request(port, "GET", query.replace("flow_id=7", "flow_id=8") + "&record_type=A")[1]["data"]["records"], [])
            for record_type in ("AAAA", "HTTPS"):
                status, response = request(port, "GET", query + "&record_type=" + record_type)
                self.assertEqual(status, 200)
                self.assertEqual(response["data"]["records"], [])

    def test_connection_samples_record_the_winning_policy_and_nat_interface(self):
        spec = {"info": {"version": "0.26.3"}, "paths": {
            "/connections": {"get": {"operationId": "get_connects_info"}},
            "/routes": {"get": {"operationId": "get_routing_status"}},
        }}
        for dns_priority, flow_id, wan in ((400, 9, "wan1"), (100, 12, "wan2")):
            with self.subTest(dns_priority=dns_priority), serve_fixture(spec, "multi-flow-geo", dns_priority=dns_priority) as (port, _, _):
                routes = request(port, "GET", "/routes")[1]["data"]["ipv4_wan"]
                wan_id = next(route["info"]["ifindex"] for route in routes if route["owner"]["Link"] == WAN[wan])
                target, control = request(port, "GET", "/connections")[1]["data"]
                self.assertEqual((target["flow_id"], target["ifindex"], target["gress"]), (flow_id, wan_id, 1))
                self.assertEqual((control["src_ip"], control["flow_id"]), (TV["ip"], 0))


if __name__ == "__main__":
    unittest.main()
