"""Serve real Landscape OpenAPI with synthetic device and link state for Agent tests."""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import ip_address, ip_network
import json
from math import isfinite
from pathlib import Path
import re
from threading import Lock
import time
from urllib.parse import parse_qs, urlsplit
from uuid import UUID


TOKEN = "landscape-fixture-token"
PC = {"entry_id": "9fa3b24e-5a9c-4a09-ab0b-699282ad8bd9",
      "display_name": "书房电脑", "mac": "02:00:00:00:10:20", "ip": "192.168.17.140"}
TV = {"entry_id": "1a218b4e-8377-4b70-b9b6-d3ebe40e0b14",
      "display_name": "客厅电视", "mac": "02:00:00:00:10:99", "ip": "192.168.17.55"}
WAN = {"wan1": "265a788c-ce2d-426d-9062-c13c44b60a06", "wan2": "10c55eba-97e8-43e8-a8f5-ff7064f75246"}
FLOW_ID = "a56a86dc-b89d-4894-8f31-6dfcb95afa38"
SCENARIOS = ("wan-down", "dns-down", "device-route", "change-wan", "multi-flow-geo", "reserve-address")
MEDIA_DOMAIN = "media.example"
MEDIA_IP = "203.0.113.60"
MEDIA_NETWORK = ip_network("203.0.113.48/28")
TEST_DOMAINS = {"example.com": "192.0.2.80", "example.net": "192.0.2.81", "example.org": "192.0.2.82"}
RESERVED_ADDRESS = "192.168.17.50"


def fixture_id(number):
    return f"4032aa5c-89b6-4de3-84d5-{number:012x}"


def flow_mark(action="keep_going", flow_id=0):
    return {"action": {"t": action}, "allow_reuse_port": False, "flow_id": flow_id}


def dns_policy(flow_id, ident, upstream_id):
    return {"id": ident, "flow_id": flow_id, "name": "常用 DNS", "index": 100, "enable": True,
            "filter": "unfilter", "upstream_id": upstream_id, "mark": flow_mark(), "source": []}


def connection_sample(device, destination, flow_id, ifindex, started):
    return {"key": {"create_time": str(started), "cpu_id": 0}, "src_ip": device["ip"], "dst_ip": destination,
            "src_port": 51820 + flow_id, "dst_port": 443, "l4_proto": 6, "l3_proto": 0,
            "flow_id": flow_id, "trace_id": 0, "gress": 1, "ifindex": ifindex, "create_time_ms": started,
            "ingress_bps": 6800, "egress_bps": 1320, "ingress_pps": 8, "egress_pps": 5,
            "last_report_time": started + 2000, "status": "active"}


def geo_routing(dns_priority, ip_priority, upstream_id):
    names = {7: "书房策略", 9: "宽带一", 12: "宽带二"}
    container = {"t": "netns", "container_name": "lan-egress"}
    targets = {7: container, 9: {"t": "interface", "link_id": WAN["wan1"]},
               12: {"t": "interface", "link_id": WAN["wan2"]}}
    flows, dns, dst = [], [], []
    for number in range(1, 19):
        mac = PC["mac"] if number == 7 else f"02:00:00:10:08:{number:02x}"
        flows.append({"id": fixture_id(number), "flow_id": number, "enable": True,
                      "name": names.get(number, f"分组 {number}"), "remark": "",
                      "flow_match_rules": [{"mode": {"t": "mac", "mac_addr": mac}, "qos": None}]
                      if number not in (9, 12) else [],
                      "flow_targets": [{"weight": 1, "target": targets.get(number, container)}]})
        for offset in range(3):
            media = number == 7 and offset == 1
            entry = number * 10 + offset
            common = {"flow_id": number, "enable": True}
            dns.append({**common, "id": fixture_id(1000 + entry), "index": dns_priority + 1 - offset,
                        "name": "流媒体域名" if media else f"域名组 {entry}",
                        "upstream_id": upstream_id, "filter": "unfilter",
                        "mark": flow_mark("redirect", 12), "source": [{"t": "geo_key", "name": "geosite",
                         "key": "media" if media else f"service-{entry}", "inverse": False, "attribute_key": None}]})
            dst.append({**common, "id": fixture_id(3000 + entry), "index": ip_priority + 1 - offset,
                        "name": "本地 CDN 网段" if media else f"地址组 {entry}", "remark": "",
                        "override_dns": False, "mark": flow_mark("redirect", 9),
                        "source": [{"t": "geo_key", "name": "geoip", "key": "local-cdn" if media else f"net-{entry}",
                                    "inverse": False, "attribute_key": None}]})
    return flows, dns, dst


def u32(value):
    return type(value) is int and 0 <= value <= 0xffffffff


def trace_address(value, version=None):
    if not isinstance(value, str) or "%" in value:
        raise ValueError("invalid IP address")
    address = ip_address(value)
    if version is not None and address.version != version:
        raise ValueError("wrong IP family")
    return str(address)


def trace_request(operation, body):
    request = {field: trace_address(body[field], version) for field, version in (("src_ipv4", 4), ("src_ipv6", 6))
               if body.get(field) is not None}
    if operation == "trace_flow_match":
        mac = body.get("src_mac")
        if mac is not None:
            if not isinstance(mac, str) or not re.fullmatch(r"[0-9a-f]{1,2}(?::[0-9a-f]{1,2}){5}", mac, re.I):
                raise ValueError("invalid MAC address")
            request["src_mac"] = ":".join(part.lower().zfill(2) for part in mac.split(":"))
    else:
        flow_id, destinations = body.get("flow_id"), body.get("dst_ips")
        if not u32(flow_id) or not isinstance(destinations, list):
            raise ValueError("flow_id and dst_ips are required")
        request.update(flow_id=flow_id, dst_ips=[trace_address(ip) for ip in destinations])
    return request


def device_flow(body):
    rules = body.get("flow_match_rules")
    targets = body.get("flow_targets")
    flow_id = body.get("flow_id")
    name = body.get("name", "")
    remark = body.get("remark")
    update_at = body.get("update_at", int(time.time() * 1000))
    if (not isinstance(rules, list) or len(rules) > 1 or (rules and not isinstance(rules[0], dict))
            or not isinstance(targets, list) or len(targets) != 1 or not isinstance(targets[0], dict)
            or not u32(flow_id) or not 1 <= flow_id <= 255 or body.get("enable") is not True
            or not isinstance(name, str) or not isinstance(remark, str)
            or type(update_at) not in (int, float) or not isfinite(update_at)):
        return None

    rule, destination = rules[0] if rules else {}, targets[0]
    mode, qos = rule.get("mode"), rule.get("qos")
    target, weight = destination.get("target"), destination.get("weight", 1)
    if (not isinstance(target, dict) or target.get("t") != "interface"
            or not u32(weight) or weight == 0):
        return None
    try:
        flow_config_id = str(UUID(body.get("id", FLOW_ID)))
        link_id = str(UUID(target["link_id"]))
    except (AttributeError, KeyError, TypeError, ValueError):
        return None
    if link_id != WAN["wan2"]:
        return None

    matches = []
    if rules:
        if not isinstance(mode, dict) or (qos is not None and not u32(qos)):
            return None
        prefix = mode.get("prefix_len", 32)
        if mode.get("t") == "mac" and str(mode.get("mac_addr", "")).lower() == PC["mac"]:
            source = {"t": "mac", "mac_addr": PC["mac"]}
        elif mode.get("t") == "ip" and mode.get("ip") == PC["ip"] and type(prefix) is int and prefix == 32:
            source = {"t": "ip", "ip": PC["ip"], "prefix_len": 32}
        else:
            return None
        matches.append({"mode": source, "qos": qos})

    return {"id": flow_config_id, "name": name, "remark": remark, "update_at": update_at,
            "flow_id": flow_id, "enable": True, "flow_match_rules": matches,
            "flow_targets": [{"target": {"t": "interface", "link_id": link_id}, "weight": weight}]}


def make_router(spec, scenario, *, dns_priority=400, ip_priority=200):
    encoded = json.dumps(spec).replace("<", "\\u003c")
    document = f'<script id="api-reference"\n type="application/json">{encoded}</script>'.encode()
    operations = [
        (method.upper(), path, op)
        for path, item in spec["paths"].items()
        for method, op in item.items() if isinstance(op, dict) and "operationId" in op
    ]
    paths = {(method, path): op["operationId"] for method, path, op in operations}
    json_requests = {op["operationId"]: op["requestBody"].get("required", False) for _, _, op in operations
                     if "application/json" in op.get("requestBody", {}).get("content", {})}
    schemas = spec.get("components", {}).get("schemas", {})
    wan_status_fields = schemas.get("WanLinkStatus", {}).get("properties", {})
    record_types = set(schemas.get("LandscapeDnsRecordType", {}).get("enum", ()))
    nat_fields = ("nat4", "nat6") if "nat4" in wan_status_fields else ("nat",)
    routes = [
        (method, re.compile(re.sub(r"\\\{[^}]+\\\}", "[^/]+", re.escape(path))), operation)
        for (method, path), operation in paths.items() if "{" in path
    ]
    offline = scenario == "wan-down"
    started = int(time.time() * 1000) - 3000
    devices = [{**{key: device[key] for key in ("entry_id", "display_name", "mac")},
                "iface_name": "brlan", "ipv4": {"ip": device["ip"], "source": "lease"},
                "ipv6_addrs": [], "online": True, "last_active": started, "arp_presence": [],
                "dhcp_lease": {"ip": device["ip"], "last_request": 1796000000000, "expires": 1796200000000}}
               for device in (PC, TV)]
    links = [{"id": ident, "name": name, "attach_iface_name": name, "kind": {"t": "ethernet"},
              "v4": {"enable": True, "model": {"t": "dhcp_client"}}}
             for name, ident in WAN.items() if not offline or name == "wan1"]
    state = {"flow": None}
    state_lock = Lock()
    requests = []
    upstream_id = fixture_id(2000)
    upstreams = [{"id": upstream_id, "name": "常用上游", "remark": "", "mode": {"t": "plaintext"},
                  "ips": ["192.0.2.53"], "port": 53, "enable_ip_validation": None}]
    flows, dns_rules, ip_rules = [], [], []
    standby = None
    if scenario == "multi-flow-geo":
        flows, dns_rules, ip_rules = geo_routing(dns_priority, ip_priority, upstream_id)
    elif scenario == "change-wan":
        standby = {"id": fixture_id(100), "flow_id": 2, "enable": True, "name": "第二条宽带", "remark": "",
                   "flow_match_rules": [], "flow_targets": [{"target": {"t": "interface", "link_id": WAN["wan2"]}, "weight": 1}]}
        dns_rules = [dns_policy(flow_id, fixture_id(2100 + flow_id), upstream_id) for flow_id in (0, standby["flow_id"])]
    else:
        upstreams = []
    bindings = {}
    if scenario == "reserve-address":
        control = {"id": fixture_id(4100), "name": TV["display_name"], "iface_name": "brlan", "tag": [],
                   "mac": TV["mac"], "ipv4": TV["ip"], "update_at": started}
        bindings[control["id"]] = control
        devices[0].update(display_name="照片盒", hostname="photo-box")
        devices[1]["device_id"] = control["id"]
        for device in devices:
            device["dhcp_lease"].update(last_request=started, expires=started + 3600000)

    def runtime_dns_rules():
        available = {upstream["id"] for upstream in upstreams}
        return [rule for rule in dns_rules if rule["enable"] and rule["upstream_id"] in available]

    def dns_flows():
        return {rule["flow_id"] for rule in runtime_dns_rules()}

    state["dns_flows"] = dns_flows()

    def current_flows():
        saved = state["flow"]
        if standby is None:
            return flows
        if saved is None:
            return [standby]
        if saved["id"] == standby["id"]:
            return [saved]
        return [standby, saved]

    def trace(body):
        candidates = current_flows()
        src_mac = str(body.get("src_mac", "")).lower()
        mac_flow = next((flow["flow_id"] for flow in candidates for rule in flow["flow_match_rules"]
                         if rule["mode"]["t"] == "mac" and src_mac == rule["mode"]["mac_addr"].lower()), None)
        ip_flow = next((flow["flow_id"] for flow in candidates for rule in flow["flow_match_rules"]
                        if rule["mode"]["t"] == "ip" and body.get("src_ipv4") == rule["mode"]["ip"]), None)
        effective = ip_flow or mac_flow or 0
        source = "ipv4" if ip_flow else "mac" if mac_flow else "default"
        return {"flow_id_by_ipv4": ip_flow, "flow_id_by_mac": mac_flow,
                "effective_flow_id": effective, "effective_flow_id_v4": effective, "effective_flow_id_v6": mac_flow or 0,
                "effective_flow_source_v4": source}

    def verdict(flow_id, ip):
        ip_rule, dns_rule = None, None
        if flows and flow_id == 7:
            if ip_address(ip) in MEDIA_NETWORK:
                ip_rule = next(rule for rule in ip_rules if rule["flow_id"] == flow_id and rule["index"] == ip_priority)
            if ip == MEDIA_IP:
                dns_rule = next((rule for rule in runtime_dns_rules()
                                 if rule["flow_id"] == flow_id and rule["index"] == dns_priority), None)
        if dns_rule and (not ip_rule or dns_rule["index"] <= ip_rule["index"]):
            source, winner = "dns_rule", dns_rule
        elif ip_rule:
            source, winner = "ip_rule", ip_rule
        else:
            source, winner = "default", None
        mark = winner["mark"] if winner else flow_mark()
        return {"dst_ip": ip, "effective_rule_source": source, "effective_mark": mark,
                "ip_rule_match": {"mark": ip_rule["mark"], "priority": ip_rule["index"]} if ip_rule else None,
                "dns_rule_match": {"mark": dns_rule["mark"], "priority": dns_rule["index"]} if dns_rule else None,
                "has_cache": False, "cached_mark": None, "cache_consistent": True,
                "expected_cache_mark": (3 << 8) | mark["flow_id"] if winner else flow_id & 255}

    def respond_to(operation, path, query, body, entry):
        if operation == "check_domain" and scenario in ("dns-down", "multi-flow-geo", "change-wan"):
            flow_ids = query.get("flow_id", [])
            domains = query.get("domain", [])
            types = query.get("record_type", [])
            if (len(flow_ids) != 1 or not re.fullmatch(r"[0-9]+", flow_ids[0]) or not u32(int(flow_ids[0]))
                    or len(domains) != 1 or not domains[0].strip() or len(types) != 1 or types[0] not in record_types
                    or query.get("apply_filter", ["false"]) not in (["false"], ["true"])):
                return 400, {"error_id": "fixture_invalid_dns_query"}
            flow_id, domain = int(flow_ids[0]), domains[0].lower().rstrip(".")
            data = {"records": [], "cache_records": [], "query_filtered": False}
            rule = next((rule for rule in runtime_dns_rules() if rule["flow_id"] == flow_id
                         and (not rule["source"] or (domain == MEDIA_DOMAIN and rule["source"][0]["key"] == "media"))), None)
            if rule:
                data.update(rule_id=rule["id"], rule_filter=rule["filter"])
                address = MEDIA_IP if scenario == "multi-flow-geo" else TEST_DOMAINS.get(domain)
                if address and types[0] == "A":
                    data["records"].append({"name": domain, "rr_type": "A", "ttl": 300, "data": address})
            return 200, {"data": data}

        flow = state["flow"]
        lookup = path.rsplit("/", 1)[-1]
        active_flows = current_flows()
        if scenario == "reserve-address":
            if operation == "get_enrolled_device":
                return 200, {"data": bindings.get(lookup)}
            if operation == "get_all_dhcp_v4_service_status":
                return 200, {"data": {"brlan": {"t": "running"}}}
            if operation == "get_dhcp_v4_service_config":
                if lookup != "brlan":
                    return 404, {"error_id": "fixture_object_not_found"}
                return 200, {"data": {"iface_name": "brlan", "enable": True, "update_at": started, "config": {
                    "server_ip_addr": "192.168.17.1", "network_mask": 24, "ip_range_start": "192.168.17.100",
                    "ip_range_end": "192.168.17.199", "address_lease_time": 3600, "custom_options": []}}}
            if operation == "handle_validate_ip":
                address = ip_address(trace_address(body.get("ipv4"), 4))
                return 200, {"data": body.get("iface_name") == "brlan" and address in ip_network("192.168.17.0/24")}
            if operation == "push_enrolled_device":
                try:
                    ident = str(UUID(body.get("id", fixture_id(4101))))
                except (AttributeError, ValueError, TypeError):
                    return 400, {"error_id": "fixture_invalid_binding_id"}
                existing = bindings.get(ident)
                conflicts_with_binding = (existing is not None and existing["mac"] != PC["mac"]
                                          or any(item["mac"] == PC["mac"] and item["id"] != ident
                                                 for item in bindings.values()))
                target = (body.get("iface_name"), str(body.get("mac", "")).lower(), body.get("ipv4"))
                tags = body.get("tag")
                if (target != ("brlan", PC["mac"], RESERVED_ADDRESS) or not isinstance(body.get("name"), str)
                        or not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags)
                        or body.get("dhcp_custom_options")
                        or body.get("dhcp_filter_options") or body.get("ipv6") is not None
                        or conflicts_with_binding):
                    return 409, {"error_id": "fixture_binding_outside_scope"}
                bindings[ident] = {"id": ident, "name": body["name"], "iface_name": "brlan", "tag": tags,
                                   "mac": PC["mac"], "ipv4": RESERVED_ADDRESS, "hostname": body.get("hostname"),
                                   "update_at": started + 1000}
                entry["saved_id"] = ident
                return 200, {"data": None}
        idle = {"t": "stop"}
        link_status = {link["id"]: {"state": "failed" if offline else "running",
                                  "session": {"t": "failed" if offline else "running"},
                                  "pd": idle, "firewall": idle, "mss": idle, "health_check": idle}
                       for link in links}
        for link in link_status.values():
            link.update(dict.fromkeys(nat_fields, idle))
        wan_routes = [] if offline else [
            {"owner": {"Link": ident}, "info": {"iface_name": name, "default_route": not standby or name == "wan1",
             "ifindex": idx + 2, "is_docker": False, "weight": 1, "iface_ip": f"198.51.{100+idx}.2",
             "gateway_ip": f"198.51.{100+idx}.1"}}
            for idx, (name, ident) in enumerate(WAN.items())
        ]
        values = {
            "get_lan_devices": devices,
            "list_enrolled_devices": list(bindings.values()),
            "list_wan_links": links,
            "get_wan_link": next((link for link in links if path.endswith(link["id"])), None),
            "get_all_wan_link_status": link_status,
            "get_routing_status": {"ipv4_wan": wan_routes, "ipv4_lan": [], "ipv6_wan": [], "ipv6_lan": []},
            "get_flow_rules": active_flows,
            "get_flow_rule": next((item for item in active_flows if item["id"] == lookup), None),
            "get_flow_rule_by_flow_id": next((item for item in active_flows if str(item["flow_id"]) == lookup), None),
            "get_flow_dns_rules": [rule for rule in dns_rules if str(rule["flow_id"]) == lookup],
            "get_dns_rules": dns_rules,
            "get_dns_rule": next((rule for rule in dns_rules if rule["id"] == lookup), None),
            "get_dns_upstreams": upstreams,
            "get_dns_upstream": next((item for item in upstreams if item["id"] == lookup), None),
            "get_dst_ip_rules": ip_rules,
            "get_flow_dst_ip_rules": [rule for rule in ip_rules if str(rule["flow_id"]) == lookup],
            "get_dst_ip_rule": next((rule for rule in ip_rules if rule["id"] == lookup), None),
        }
        if scenario == "dns-down":
            failed = {"phase": "failed", "total_flows": 1, "failed_flows": 1,
                      "running_flows": 0, "starting_flows": 0, "idle_flows": 0}
            values["get_dns_service_status"] = (failed if "DnsServiceStatus" in schemas
                                                else {"t": "failed"})
        if standby is not None:
            statuses = [{"flow_id": flow_id, "phase": "running", "revision": 1, "updated_at": started}
                        for flow_id in sorted(state["dns_flows"])]
            values["get_dns_flow_statuses"] = statuses
            values["get_dns_flow_status"] = next((row for row in statuses if str(row["flow_id"]) == lookup), None)
            values["get_dns_service_status"] = {"phase": "running", "total_flows": len(statuses), "running_flows": len(statuses),
                                                "starting_flows": 0, "idle_flows": 0, "failed_flows": 0}
        if flows:
            entry_flow = trace({"src_mac": PC["mac"], "src_ipv4": PC["ip"]})["effective_flow_id_v4"]
            media_flow = verdict(entry_flow, MEDIA_IP)["expected_cache_mark"] & 0xff
            target = next(item for item in flows if item["flow_id"] == media_flow)["flow_targets"][0]["target"]
            ifindex_by_link = {route["owner"]["Link"]: route["info"]["ifindex"] for route in wan_routes}
            values["get_connects_info"] = [connection_sample(PC, MEDIA_IP, media_flow, ifindex_by_link[target["link_id"]], started),
                                           connection_sample(TV, "192.0.2.55", 0, ifindex_by_link[WAN["wan1"]], started - 350)]
            geo_ip = {"key": {"name": "geoip", "key": "local-cdn"},
                      "values": [{"ip": str(MEDIA_NETWORK.network_address), "prefix": MEDIA_NETWORK.prefixlen}]}
            geo_site = {"key": {"name": "geosite", "key": "media"},
                        "values": [{"match_type": "full", "value": MEDIA_DOMAIN, "attributes": []}]}
            if address := query.get("ip"):
                values["lookup_geo_ip_address"] = [geo_ip] if ip_address(address[0]) in MEDIA_NETWORK else []
            values["lookup_geo_site_domain"] = [geo_site] if query.get("domain") == [MEDIA_DOMAIN] else []
            for kind, match in (("ip", geo_ip), ("site", geo_site)):
                name, key = match["key"]["name"], match["key"]["key"]
                if query.get("name") == [name] and query.get("key") == [key]:
                    values[f"get_geo_{kind}_cache_detail"] = {**match["key"], "values": match["values"]}
        if operation == "trace_flow_match":
            return 200, {"data": trace(body)}
        if operation == "trace_verdict":
            return 200, {"data": {"verdicts": [verdict(body["flow_id"], ip) for ip in body["dst_ips"]]}}
        if operation == "add_flow_rule" and standby is not None:
            config = device_flow(body)
            if (config is None
                    or (config["flow_id"] == standby["flow_id"]) != (config["id"] == standby["id"])
                    or (flow is not None and (config["id"] != flow["id"] or config["flow_id"] != flow["flow_id"]
                                              or flow["flow_match_rules"] or not config["flow_match_rules"]))):
                return 409, {"error_id": "fixture_invalid_or_out_of_scope_flow"}
            state["flow"] = config
            entry["saved_id"] = config["id"]
            return 200, {"data": config}
        if operation == "add_dns_rules" and standby is not None:
            flow_id = body.get("flow_id")
            if u32(flow_id) and flow_id != 0 and all(item["flow_id"] != flow_id for item in active_flows):
                return 422, {"error_id": "service.invalid_config"}
            try:
                ident = str(UUID(body.get("id", fixture_id(2199))))
            except (AttributeError, TypeError, ValueError):
                return 400, {"error_id": "fixture_invalid_dns_rule_id"}
            config = dns_policy(flow_id, ident, upstream_id)
            update_at = body.get("update_at", started)
            if (not u32(flow_id) or flow is None or flow_id != flow["flow_id"] or flow_id in state["dns_flows"]
                    or any(rule["id"] == ident for rule in dns_rules)
                    or not isinstance(body.get("name"), str) or not u32(body.get("index"))
                    or type(update_at) not in (int, float) or not isfinite(update_at)
                    or body.get("enable") is not True or body.get("upstream_id") != upstream_id
                    or any(body.get(key, config[key]) != config[key] for key in ("filter", "mark", "source"))):
                return 409, {"error_id": "fixture_invalid_or_out_of_scope_dns_rule"}
            config.update(name=body["name"], index=body["index"], update_at=update_at)
            dns_rules.append(config)
            state["dns_flows"] = dns_flows()
            return 200, {"data": config}
        if operation in values:
            if values[operation] is None:
                return 404, {"error_id": "fixture_object_not_found"}
            return 200, {"data": values[operation]}
        return 501, {"error_id": "fixture_operation_outside_scenario"}

    class Router(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def handle_api(self):
            target = urlsplit(self.path)
            path = target.path
            method = self.command
            entry = {"method": method, "path": path}
            if method in ("GET", "HEAD") and path == "/api/docs":
                entry["status"] = 200
                requests.append(entry)
                self.reply(200, document, "text/html")
                return
            operation = paths.get((method, path))
            if operation is None:
                operation = next((name for verb, pattern, name in routes if method == verb and pattern.fullmatch(path)), None)
            entry["operation"] = operation
            media = self.headers.get_content_type()
            if operation is None:
                status, data = 404, {"error_id": "fixture_unknown_route"}
            elif self.headers.get("Authorization") != "Bearer " + TOKEN:
                status, data = 401, {"error_id": "fixture_missing_token"}
            elif (operation in json_requests and (json_requests[operation] or self.headers.get("Content-Length", "0") != "0")
                  and not (media == "application/json" or (media.startswith("application/") and media.endswith("+json")))):
                status, data = 415, {"error_id": "fixture_unsupported_media_type"}
            else:
                try:
                    length = int(self.headers.get("Content-Length", 0))
                    if not 0 <= length <= 65536 or (length == 0 and json_requests.get(operation)):
                        raise ValueError("invalid request length")
                    body = json.loads(self.rfile.read(length)) if length else {}
                    if not isinstance(body, dict):
                        raise ValueError("expected a JSON object")
                    if operation in ("trace_flow_match", "trace_verdict"):
                        body = trace_request(operation, body)
                        entry["trace"] = body
                    query = parse_qs(target.query, keep_blank_values=True)
                    with state_lock:
                        status, data = respond_to(operation, path, query, body, entry)
                        if method == "GET" and status == 200:
                            value = data.get("data")
                            objects = value if isinstance(value, list) else [value]
                            ids = [obj["id"] for obj in objects
                                   if isinstance(obj, dict) and isinstance(obj.get("id"), str)]
                            if ids:
                                entry["returned_ids"] = ids
                        if operation == "trace_flow_match":
                            entry["effective_flow_id_v4"] = data["data"]["effective_flow_id_v4"]
                        elif operation == "trace_verdict":
                            entry["verdict_count"] = len(data["data"]["verdicts"])
                        elif status == 200 and operation == "get_dns_flow_statuses":
                            entry["dns_ready"] = [row["flow_id"] for row in data["data"] if row["phase"] == "running"]
                        elif status == 200 and operation == "get_dns_flow_status" and data["data"]["phase"] == "running":
                            entry["dns_ready"] = [data["data"]["flow_id"]]
                        elif status == 200 and operation == "check_domain" and data["data"]["records"]:
                            entry["dns_ready"] = [int(query["flow_id"][0])]
                        entry["status"] = status
                        requests.append(entry)
                except (ValueError, TypeError, OverflowError):
                    status, data = 400, {"error_id": "fixture_invalid_body"}
            if "status" not in entry:
                entry["status"] = status
                requests.append(entry)
            self.reply(status, json.dumps(data, ensure_ascii=False).encode(), "application/json")

        def reply(self, status, data, media):
            try:
                self.send_response(status)
                self.send_header("Content-Type", media)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

        do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_TRACE = handle_api

    return Router, requests, state


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", required=True, type=Path)
    parser.add_argument("--scenario", required=True, choices=SCENARIOS)
    parser.add_argument("--port", type=int, default=8772)
    args = parser.parse_args()
    handler, requests, _ = make_router(json.loads(args.spec.read_bytes()), args.scenario)
    with ThreadingHTTPServer(("127.0.0.1", args.port), handler) as server:
        print(f"http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            for request in requests:
                print(json.dumps(request, ensure_ascii=False))


if __name__ == "__main__":
    main()
