import argparse
import http.client
from ipaddress import ip_address
import json
import os
from pathlib import Path
import re
import ssl
import sys
from urllib.parse import quote, unquote, urlsplit


METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")
REQUEST_OPTIONS = ("path", "query", "body", "json", "raw", "content_type", "output")
PRIVATE_RESPONSES = {
    "login_handler", "export_init_config",
    "list_wan_links", "get_wan_link", "create_wan_link", "update_wan_link",
    "get_wifi_service_config",
    "list_gateway_rules", "get_gateway_rule", "create_gateway_rule",
    "list_certs", "get_cert", "create_cert", "cancel_cert", "issue_cert", "renew_cert", "revoke_cert",
    "list_cert_accounts", "get_cert_account", "create_cert_account", "register_cert_account",
    "verify_cert_account", "deactivate_cert_account",
    "list_provider_profiles", "get_provider_profile", "create_provider_profile", "update_provider_profile",
}
CHECKS = {
    "lan": ("get_lan_devices",),
    "dns": ("get_dns_service_status", "get_dns_upstreams", "get_dns_flow_statuses"),
    "wan": ("get_all_wan_link_status", "get_routing_status", "list_wan_links"),
}


def parse_spec(body):
    source = body.decode("utf-8-sig").strip()
    if not source.startswith("{"):
        for attrs, script in re.findall(r"<script\b([^>]*)>(.*?)</script\s*>", source, re.I | re.S):
            if re.search(r"""\sid\s*=\s*(["'])api-reference\1""", attrs, re.I):
                source = script
                break
        else:
            raise ValueError("找不到实例内嵌的 OpenAPI。可用 --spec 指定该版本的规范")
    spec = json.loads(source)
    if not isinstance(spec, dict) or not isinstance(spec.get("openapi"), str) or not isinstance(spec.get("paths"), dict):
        raise ValueError("响应缺少 OpenAPI 版本或 paths")
    return spec


def operations(spec):
    for path, item in spec["paths"].items():
        for method in METHODS:
            operation = item.get(method)
            if operation and operation.get("operationId"):
                yield path, method.upper(), item, operation


def search_operations(rows, query):
    text = query.lower()
    matches = []
    for path, method, _, operation in rows:
        tags = operation.get("tags", [])
        summary = operation.get("summary", "")
        fields = [method, path, operation["operationId"], summary, operation.get("description", ""), *tags]
        if any(text in field.lower() for field in fields if field is not None):
            matches.append({"method": method, "path": path, "operationId": operation["operationId"],
                            "tags": tags, "summary": summary})
    return matches


def operation_row(rows, operation_id):
    matches = [row for row in rows if row[3]["operationId"] == operation_id]
    if len(matches) != 1:
        problem = "operationId 重复" if matches else "规范中找不到 operationId"
        raise ValueError(f"{problem} {operation_id}")
    return matches[0]


def reference(spec, ref):
    if not ref.startswith("#/"):
        raise ValueError(f"只支持规范内的引用 {ref}")
    current = spec
    for segment in unquote(ref[2:]).split("/"):
        key = segment.replace("~1", "/").replace("~0", "~")
        if not isinstance(current, dict) or key not in current:
            raise ValueError(f"规范缺少引用 {ref}")
        current = current[key]
    return current


def dereference(spec, value):
    visited = set()
    while isinstance(value, dict) and "$ref" in value:
        ref = value["$ref"]
        if ref in visited:
            raise ValueError(f"循环引用 {ref}")
        visited.add(ref)
        value = reference(spec, ref)
    return value


def parameters(spec, item, operation):
    result = {}
    for entry in item.get("parameters", []) + operation.get("parameters", []):
        param = dereference(spec, entry)
        result[param["in"], param["name"]] = param
    return list(result.values())


def describe(spec, row, request_only, references):
    path, method, item, operation = row
    definition = {key: operation[key] for key in ("operationId", "requestBody") if key in operation} if request_only else operation
    security = operation.get("security", spec.get("security"))
    operation = {**definition, "parameters": parameters(spec, item, operation)}
    if security is not None:
        operation["security"] = security

    def collect(value):
        if isinstance(value, dict):
            ref = value.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/") and ref not in references:
                references[ref] = reference(spec, ref)
                collect(references[ref])
            for child in value.values():
                collect(child)
        elif isinstance(value, list):
            for child in value:
                collect(child)

    collect(operation)
    return {"method": method, "path": path, "operation": operation}


def pairs(entries):
    result = []
    for entry in entries or []:
        key, sep, value = entry.partition("=")
        if not key or not sep:
            raise ValueError(f"参数需要 KEY=VALUE 格式，收到 {key}")
        result.append((key, value))
    return result


def endpoint(spec, row, args):
    route, _, item, operation = row
    params = parameters(spec, item, operation)
    path_args = pairs(args.path)
    path_values = dict(path_args)
    query = pairs(args.query)
    if len(path_values) != len(path_args):
        raise ValueError("路径参数重复")
    for where, values in (("path", path_args), ("query", query)):
        names = {key for key, _ in values}
        declared = {param["name"]: param for param in params if param["in"] == where}
        for key in sorted(names - declared.keys()):
            raise ValueError(f"未知的 {where} 参数 {key}")
        for key, param in declared.items():
            if param.get("required") and key not in names:
                raise ValueError(f"缺少 {where} 参数 {key}")

    def substitute(match):
        name = match[1]
        value = path_values.get(name)
        if value in (None, "", ".", ".."):
            raise ValueError(f"路径参数 {name} 无效")
        return quote(value, safe="")

    path = re.sub(r"\{([^{}]+)\}", substitute, route)
    if (not path.startswith("/") or path.startswith("//") or re.search(r"[\\?#{}\s\x00-\x1f]", path)
            or any(re.fullmatch(r"(\.|%2e){1,2}", part, re.I) for part in path.split("/"))):
        raise ValueError("规范给出的路由路径无效")
    if query:
        path += "?" + "&".join(f"{quote(key, safe='')}={quote(value, safe='')}" for key, value in query)
    return path


def request_body(spec, operation, args):
    declaration = dereference(spec, operation.get("requestBody")) or {}
    if sum(value is not None for value in (args.body, args.json, args.raw)) > 1:
        raise ValueError("--body、--json 和 --raw 只能选一种")
    if (args.raw is not None) != (args.content_type is not None):
        raise ValueError("--raw 和 --content-type 需要一起使用")
    file = args.body if args.body is not None else args.raw
    if file is None and args.json is None:
        if declaration.get("required"):
            raise ValueError("该操作需要请求体")
        return None, None

    content_type = args.content_type or "application/json"
    media = content_type.split(";", 1)[0].strip().lower()
    if "content" in declaration and media not in declaration["content"]:
        raise ValueError(f"规范未声明请求类型 {media}")
    if args.json is not None:
        body = args.json.encode("utf-8")
    else:
        body = sys.stdin.buffer.read() if file == "-" else Path(file).read_bytes()
    if args.raw is None:
        def reject_constant(_value):
            raise ValueError("JSON 格式无效")

        try:
            json.loads(body.decode("utf-8"), parse_constant=reject_constant)
        except UnicodeDecodeError:
            raise ValueError("JSON 格式无效") from None
    return body, content_type


def management_url(address):
    if not address or re.search(r"[\\\s\x00-\x1f]", address):
        raise ValueError("请通过 --url 或 LANDSCAPE_URL 指定管理地址")
    url = urlsplit(address)
    if (url.scheme not in ("http", "https") or not url.hostname
            or url.username is not None or url.password is not None or re.search(r"[?#]", address)):
        raise ValueError("管理地址须使用 HTTP(S) 且只包含主机、端口和可选路径前缀")
    return url


def target_id(url):
    port = url.port if url.port is not None else (443 if url.scheme == "https" else 80)
    return url.scheme, url.hostname, port, url.path.rstrip("/")


class Connection:
    def __init__(self, args):
        self.url = management_url(args.url or os.getenv("LANDSCAPE_URL"))
        self.headers = {"Accept": "*/*"}
        self.context = None
        if self.url.scheme == "https":
            self.context = ssl.create_default_context()
            ca_file = args.ca or os.getenv("LANDSCAPE_CA_FILE")
            if ca_file:
                self.context.load_verify_locations(cafile=ca_file)

    def authorize(self, args):
        file = args.token_file or os.getenv("LANDSCAPE_TOKEN_FILE")
        token = os.getenv("LANDSCAPE_TOKEN")
        if not file and not token:
            return
        if not args.token_file:
            configured = os.getenv("LANDSCAPE_URL")
            if not configured:
                raise ValueError("环境凭据未绑定管理地址，请设置 LANDSCAPE_URL 或使用 --token-file")
            if args.url and target_id(self.url) != target_id(management_url(configured)):
                raise ValueError("管理地址已更改，请用 --token-file 指定该实例的凭据")
        if file:
            try:
                token = Path(file).read_text(encoding="utf-8-sig").strip()
                if token.startswith("{"):
                    token = json.loads(token)["data"]["token"]
            except (ValueError, TypeError, KeyError):
                raise ValueError("凭据文件中的 Bearer token 无效") from None
        if not isinstance(token, str) or not token or re.search(r"[^A-Za-z0-9._~+/=-]", token):
            raise ValueError("Bearer token 格式无效")
        self.headers["Authorization"] = f"Bearer {token}"

    def request(self, method, route, body=None, content_type=None):
        options = {"host": self.url.hostname, "port": self.url.port, "timeout": 30}
        if self.context is None:
            connection = http.client.HTTPConnection(**options)
        else:
            connection = http.client.HTTPSConnection(**options, context=self.context)
        headers = dict(self.headers)
        if body is not None:
            headers["Content-Type"] = content_type
        try:
            connection.request(method, self.url.path.rstrip("/") + route, body, headers)
            response = connection.getresponse()
            if not 200 <= response.status < 300:
                error = f"HTTP {response.status} ({method} {route.split('?')[0]})"
                try:
                    detail = json.loads(response.read(8192))
                    error_id = detail.get("error_id") if isinstance(detail, dict) else None
                    if isinstance(error_id, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", error_id):
                        error += f" error_id={error_id}"
                except (ValueError, OSError, http.client.HTTPException):
                    pass
                raise ValueError(error)
            return response.read()
        finally:
            connection.close()


def record_list(value):
    return isinstance(value, list) and all(isinstance(item, dict) for item in value)


def address_bytes(value):
    if isinstance(value, str):
        try:
            return ip_address(value.strip()).packed
        except ValueError:
            pass
    return None


def inspect_data(operation, data, match):
    if operation == "get_dns_service_status":
        if not isinstance(data, dict):
            raise ValueError("invalid_data")
        state = data.get("phase") or data.get("t")
        failed = data.get("failed_flows")
        if not isinstance(state, str) or not state or (failed is not None and (type(failed) is not int or failed < 0)):
            raise ValueError("invalid_data")
        return {"state": state, "failed_flows": failed}
    if operation == "get_all_wan_link_status":
        if not isinstance(data, dict) or any(
                not isinstance(link, dict) or not isinstance(link.get("state"), str)
                or link.get("session") is not None and not isinstance(link["session"], dict)
                for link in data.values()):
            raise ValueError("invalid_data")
        return {link_id: {"state": link["state"], "session": (link.get("session") or {}).get("t")}
                for link_id, link in data.items()}
    if operation == "get_routing_status":
        if not isinstance(data, dict):
            raise ValueError("invalid_data")
        families = [family for family in ("ipv4_wan", "ipv6_wan") if family in data]
        if not families or any(not record_list(data[family]) or any(
                not isinstance(link.get("info"), dict) or type(link["info"].get("default_route")) is not bool
                for link in data[family]) for family in families):
            raise ValueError("invalid_data")
        return {family: [{"owner": link.get("owner"), "iface": link["info"].get("iface_name"),
                          "ifindex": link["info"].get("ifindex"),
                          "address": link["info"].get("iface_ip"),
                          "gateway": link["info"].get("gateway_ip"), "health": link.get("health")}
                         for link in data[family] if link["info"].get("default_route") is True]
                for family in families}
    if not record_list(data):
        raise ValueError("invalid_data")
    if operation == "get_dns_upstreams":
        if any(not isinstance(upstream.get("mode"), dict) for upstream in data):
            raise ValueError("invalid_data")
        return {"total": len(data), "upstreams": [{"id": upstream.get("id"), "name": upstream.get("name"),
                                                   "protocol": upstream["mode"].get("t")} for upstream in data]}
    if operation == "get_dns_flow_statuses":
        return [{"flow_id": status.get("flow_id"), "state": status.get("phase")} for status in data]
    if operation == "list_wan_links":
        for link in data:
            kind, v4 = link.get("kind"), link.get("v4")
            if kind is not None and not isinstance(kind, dict) or v4 is not None and not isinstance(v4, dict):
                raise ValueError("invalid_data")
            if v4 and v4.get("model") is not None and not isinstance(v4["model"], dict):
                raise ValueError("invalid_data")
        return [{"id": link.get("id"), "name": link.get("name"), "iface": link.get("attach_iface_name"),
                 "kind": (link.get("kind") or {}).get("t"),
                 "ipv4_mode": ((link.get("v4") or {}).get("model") or {}).get("t")} for link in data]
    result = {"total": len(data), "online": sum(device.get("online") is True for device in data)}
    if any(not record_list(device.get("ipv6_addrs", [])) or (
            device.get("ipv4") is not None and not isinstance(device["ipv4"], dict)) for device in data):
        raise ValueError("invalid_data")
    devices = [{"entry_id": device.get("entry_id"), "device_id": device.get("device_id"),
                "name": device.get("display_name"), "hostname": device.get("hostname"),
                "iface": device.get("iface_name"), "mac": device.get("mac"),
                "ipv4": (device.get("ipv4") or {}).get("ip"), "online": device.get("online"),
                "ipv6": [entry["ip"] for entry in device.get("ipv6_addrs", []) if isinstance(entry.get("ip"), str)]}
               for device in data]
    if not match:
        return {**result, "devices": devices}
    address = address_bytes(match)
    if address is not None:
        result["matches"] = [device for device in devices if any(
            address_bytes(ip) == address for ip in (device["ipv4"], *device["ipv6"]))]
    else:
        query = match.lower()
        result["matches"] = [device for device in devices if any(
            isinstance(value, str) and query in value.lower() for value in (*device.values(), *device["ipv6"]))]
    return result


def inspect(spec, rows, conn, args, topic):
    results = {}
    for operation in CHECKS[topic]:
        matches = [row for row in rows if row[3]["operationId"] == operation]
        if len(matches) != 1 or matches[0][1] != "GET":
            results[operation] = {"status": "unavailable"}
            continue
        try:
            row = matches[0]
            route = endpoint(spec, row, args)
            response = json.loads(conn.request("GET", route))
            if not isinstance(response, dict):
                raise ValueError("invalid_data")
            if response.get("error_id") or response.get("data") is None:
                results[operation] = {"status": "error", "error": response.get("error_id") or "missing_data"}
            else:
                results[operation] = {"status": "ok", "data": inspect_data(operation, response["data"], args.match)}
        except json.JSONDecodeError:
            results[operation] = {"status": "error", "error": "JSON 格式无效"}
        except (TypeError, KeyError, AttributeError):
            results[operation] = {"status": "error", "error": "invalid_data"}
        except (ValueError, OSError, http.client.HTTPException) as error:
            results[operation] = {"status": "error", "error": str(error)}
    return results


def arguments():
    parser = argparse.ArgumentParser(description="按 Landscape OpenAPI 找接口和发请求")
    parser.add_argument("command", choices=("info", "spec", "search", "describe", "call", "inspect"))
    parser.add_argument("argument", nargs="?", help="搜索词、operationId 或 inspect 的 lan/dns/wan")
    parser.add_argument("extra", nargs="*", metavar="词或 ID", help="search、describe 和 inspect 支持多个参数")
    parser.add_argument("--url", help="管理站点基址，默认读取 LANDSCAPE_URL")
    parser.add_argument("--spec", help="使用指定的 OpenAPI JSON")
    parser.add_argument("--token-file", help="Bearer token 或登录响应，默认读取 LANDSCAPE_TOKEN_FILE 或 LANDSCAPE_TOKEN")
    parser.add_argument("--ca", help="CA 证书（PEM），默认读取 LANDSCAPE_CA_FILE")
    parser.add_argument("--request-only", action="store_true", help="describe 只显示请求所需字段和引用")
    parser.add_argument("--match", help="inspect lan 按设备名、地址、MAC 或接口筛选")
    parser.add_argument("--path", action="append", metavar="KEY=VALUE", help="路径参数，可重复")
    parser.add_argument("--query", action="append", metavar="KEY=VALUE", help="查询参数，可重复")
    parser.add_argument("--body", help="JSON 请求体，- 从标准输入读取")
    parser.add_argument("--json", help="直接传入 JSON（用于非敏感字段）")
    parser.add_argument("--raw", help="原始请求体，- 从标准输入读取")
    parser.add_argument("--content-type", help="--raw 的 Content-Type")
    parser.add_argument("--output", help="将响应写到新文件，默认输出原始响应")
    args = parser.parse_intermixed_args()
    if (args.command not in ("search", "describe", "inspect") and args.extra
            or args.command in ("info", "spec") and args.argument is not None
            or args.command in ("describe", "call") and not args.argument):
        raise ValueError("用 --help 查看 info、spec、search、describe、call 的用法")
    if args.command != "call" and any(getattr(args, key) is not None for key in REQUEST_OPTIONS):
        raise ValueError("请求选项只用于 call")
    if args.request_only and args.command != "describe":
        raise ValueError("--request-only 只用于 describe")
    topics = (args.argument, *args.extra)
    if args.command == "inspect" and (any(topic not in CHECKS for topic in topics) or len(set(topics)) != len(topics)):
        raise ValueError("inspect 可选不重复的 lan、dns、wan")
    if args.match is not None and (args.command != "inspect" or "lan" not in topics):
        raise ValueError("--match 只用于 inspect lan")
    return args


def print_json(value):
    print(json.dumps(value, indent=2, ensure_ascii=False))


def main():
    args = arguments()
    conn = Connection(args) if args.command in ("call", "inspect") or args.spec is None else None
    spec = parse_spec(Path(args.spec).read_bytes() if args.spec is not None else conn.request("GET", "/api/docs"))
    if args.command == "spec":
        return print_json(spec)
    rows = list(operations(spec))
    if args.command == "inspect":
        conn.authorize(args)
        output = {"version": spec.get("info", {}).get("version")}
        if args.extra:
            output["results"] = [{"topic": topic, "checks": inspect(spec, rows, conn, args, topic)}
                                 for topic in (args.argument, *args.extra)]
        else:
            output["checks"] = inspect(spec, rows, conn, args, args.argument)
        return print(json.dumps(output, ensure_ascii=False, separators=(",", ":")))
    if args.command == "info":
        return print_json({"version": spec.get("info", {}).get("version"), "openapi": spec["openapi"],
                           "operations": len(rows)})
    if args.command == "search":
        result = {"version": spec.get("info", {}).get("version")}
        if args.extra:
            result["results"] = [{"query": query, "operations": search_operations(rows, query)}
                                 for query in (args.argument, *args.extra)]
        else:
            result["operations"] = search_operations(rows, args.argument or "")
        return print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))

    if args.command == "describe":
        references = {}
        results = [describe(spec, operation_row(rows, ident), args.request_only, references)
                   for ident in (args.argument, *args.extra)]
        result = {"version": spec.get("info", {}).get("version")}
        result.update({"results": results} if args.extra else results[0])
        return print_json({**result, "references": references})

    row = operation_row(rows, args.argument)
    if args.argument in PRIVATE_RESPONSES and not args.output:
        raise ValueError("该操作可能返回敏感配置或凭据，请用 --output 指定本机新文件")
    if args.argument != "login_handler" and row[3].get("security") != []:
        conn.authorize(args)
    route = endpoint(spec, row, args)
    body, content_type = request_body(spec, row[3], args)
    if not args.output:
        return sys.stdout.buffer.write(conn.request(row[1], route, body, content_type))
    try:
        fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise ValueError("--output 文件已存在") from None
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(conn.request(row[1], route, body, content_type))
    except BaseException:
        Path(args.output).unlink(missing_ok=True)
        raise


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        main()
    except json.JSONDecodeError:
        sys.exit("JSON 格式无效")
    except (OSError, ValueError, KeyError, http.client.HTTPException) as error:
        sys.exit(str(error))
