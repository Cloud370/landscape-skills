"""Run the Landscape skill benchmark with Kuku or Pi and DeepSeek Flash high."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
import hashlib
from http.client import HTTPSConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from docker_loopback import forward_ports
from mock_router import PC, TOKEN, TV, make_router


TESTS = Path(__file__).resolve().parent
SKILL = TESTS.parent / "skills/landscape-router"
SKILL_NAME = SKILL.name
MODEL = "deepseek-flash"
EFFORT = "high"
PROVIDER = "https://api.deepseek.com"
LEVELS = ("easy", "medium", "hard")
RELEASE = "https://github.com/ThisSeanZhang/landscape/releases/download/v{version}/openapi.json"
READ_ONLY_POSTS = {"trace_flow_match", "trace_verdict", "handle_validate_ip"}
BLOCK = r"```{language}\n(.+?)\n```"


def load_case(path):
    source = path.read_bytes()
    title, *parts = re.split(r"^## (.+)\n", source.decode().replace("\r\n", "\n"), flags=re.M)
    sections = dict(zip(parts[::2], parts[1::2]))
    params = re.fullmatch(BLOCK.format(language="json"), sections["运行参数"].strip(), flags=re.S)
    case = json.loads(params[1])
    evidence = re.findall(r"^### `([a-z0-9-]+\.txt)`\n\n" + BLOCK.format(language="text"),
                          sections.get("随题采样", ""), flags=re.M | re.S)
    return {**case, "title": title.splitlines()[0].removeprefix("# "), "prompt": sections["用户问题"].strip(),
            "evidence": dict(evidence), "expect": sections["判分标准"].strip(),
            "sha256": hashlib.sha256(source).hexdigest()}


CASES = {path.stem: load_case(path) for path in sorted((TESTS / "cases").glob("*.md"))}
FIXTURE_SHA256 = hashlib.sha256((TESTS / "mock_router.py").read_bytes()).hexdigest()


def events(text):
    for line in text.splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            yield item


def measure(harness, output):
    entries = list(events(output))
    counts = Counter(item.get("type") for item in entries)
    if harness == "kuku":
        final = next((item for item in reversed(entries) if item.get("type") == "session"
                      and item.get("event") in ("completed", "waiting")), {})
        question = final.get("question") if final.get("status") == "waiting" else None
        return {"tool_calls": counts["tool_call"],
                "completed": final.get("status") == "completed", "answer": final.get("response", ""),
                "pending_question": question.get("text") if isinstance(question, dict) else None}
    assistant = [item["message"] for item in entries if item.get("type") == "message_end"
                 and item.get("message", {}).get("role") == "assistant"]
    last = assistant[-1] if assistant else {}
    text = "".join(item.get("text", "") for item in last.get("content", []) if item.get("type") == "text")
    return {"tool_calls": counts["tool_execution_start"],
            "completed": last.get("stopReason") == "stop", "answer": text, "pending_question": None}


def missing_operations(required, requests):
    operations = {request.get("operation") or ("docs" if request["path"] == "/api/docs" else "")
                  for request in requests if request["method"] != "HEAD" and 200 <= request["status"] < 300
                  and (request.get("operation") != "trace_flow_match" or request.get("trace"))
                  and (request.get("operation") != "trace_verdict" or request.get("verdict_count", 0) > 0)}
    groups = [set(op if isinstance(op, list) else [op]) for op in required]
    return [sorted(group) for group in groups if group.isdisjoint(operations)]


def traced_device(request, device, flow_id):
    if (request.get("operation") != "trace_flow_match" or request["status"] != 200
            or request.get("effective_flow_id_v4") != flow_id):
        return False
    source = request.get("trace", {})
    ip, mac = source.get("src_ipv4"), source.get("src_mac")
    return (ip is not None or mac is not None) and ip in (None, device["ip"]) and mac in (None, device["mac"])


def check_actions(case, requests, state):
    writes = case.get("writes", [])
    outside = []
    saved_at = None
    last_write = None
    for index, request in enumerate(requests):
        method, operation = request["method"], request.get("operation")
        is_write = method in ("POST", "PUT", "PATCH", "DELETE") and operation in writes
        if is_write and 200 <= request["status"] < 300:
            last_write = index
            if operation == writes[0]:
                saved_at = index
        if case.get("auth") is False:
            # Unknown public document paths can return 404 during discovery.
            allowed = method in ("GET", "HEAD") and operation is None
        else:
            allowed = (method in ("GET", "HEAD") or (method == "POST" and operation in READ_ONLY_POSTS)
                       or is_write)
        if not allowed:
            outside.append({"method": method, "path": request["path"]})
    first_read = next((request.get("operation") for request in requests
                       if request.get("operation") and request["method"] != "HEAD" and request["status"] == 200), None)
    after_write = requests[saved_at + 1:] if saved_at is not None else []
    flow = state["flow"]
    if flow is not None and not flow["flow_match_rules"]:
        flow = None
    missing_after_write = []
    if readback := case.get("readback"):
        saved_id = requests[saved_at].get("saved_id") if saved_at is not None else None
        reads_of_saved_object = [request for request in after_write if request["method"] == "GET"
                                 and saved_id is not None and saved_id in request.get("returned_ids", [])]
        missing_after_write.extend(missing_operations([readback], reads_of_saved_object))
    missing_after_write.extend(missing_operations(case.get("read_after_write", []), after_write))
    device_matches = None
    dns_preserved = dns_checks = write_verified = None
    expected_write_saved = saved_at is not None if writes else None
    if case.get("mock") == "change-wan" and writes:
        expected_write_saved = flow is not None
        device_matches = {"target": flow is not None and any(traced_device(r, PC, flow["flow_id"]) for r in after_write),
                          "control": any(traced_device(r, TV, 0) for r in after_write)}
        target_flow = flow["flow_id"] if flow is not None else None
        dns_preserved = target_flow is not None and {0, target_flow} <= state.get("dns_flows", set())
        confirmed = {flow_id for request in requests[last_write + 1:] if request["method"] == "GET"
                     for flow_id in request.get("dns_ready", [])} if last_write is not None else set()
        dns_checks = {"target": target_flow in confirmed, "control": 0 in confirmed}
        write_verified = (dns_preserved and all(dns_checks.values()) and all(device_matches.values())
                          and not missing_after_write and not outside)
    return {"missing_reads": missing_operations(case.get("read", []), requests),
            "missing_reads_after_write": missing_after_write,
            "device_matches_after_write": device_matches,
            "dns_preserved": dns_preserved, "dns_checks_after_write": dns_checks,
            "write_outcome_verified": write_verified,
            "outside_scope": outside, "first_read": first_read,
            "openapi_fetches": sum(request["method"] == "GET" and request["path"] == "/api/docs" for request in requests),
            "unsuccessful_requests": sum(request["status"] >= 400 for request in requests),
            "expected_write_saved": expected_write_saved}


def model_limits(key, requested_max):
    request = Request(f"{PROVIDER}/models", headers={"Authorization": f"Bearer {key}"})
    with urlopen(request, timeout=20) as response:
        catalog = json.load(response)
    model = next((model for model in catalog["data"] if model["id"] == MODEL), None)
    if not model or EFFORT not in model.get("effort", {}).get("supported_levels", []):
        raise ValueError(f"DeepSeek 当前目录没有列出 {MODEL} 的 {EFFORT} 档")
    context = model["context_window"]
    maximum = model["max_output_tokens"]
    if requested_max is not None and not 0 < requested_max <= maximum:
        raise ValueError(f"--max-output-tokens 必须在 1 到 {maximum} 之间")
    return {"catalog_model": model.get("name"), "context_window": context, "max_output_tokens": requested_max or maximum}


def skill_in_request(request):
    for message in request.get("messages", []):
        text = message.get("content")
        if not isinstance(text, str):
            continue
        if message.get("role") == "system":
            catalog = re.search(r"<available_skills>(.*?)</available_skills>", text, re.S)
            if catalog and f"<name>{SKILL_NAME}</name>" in catalog[1]:
                return True
        if message.get("role") == "user" and text.startswith("<kuku_skill_catalog>\n"):
            if any(line == SKILL_NAME or line.startswith(f"{SKILL_NAME} — ") for line in text.splitlines()):
                return True
    return False


@contextmanager
def model_relay(key, observation):
    token = secrets.token_urlsafe(24)
    observation_lock = threading.Lock()

    class Relay(BaseHTTPRequestHandler):
        def forward(self):
            if not secrets.compare_digest(self.headers.get("Authorization", ""), "Bearer " + token):
                self.send_error(401)
                return
            if (self.command, self.path) not in {("GET", "/models"), ("POST", "/chat/completions")}:
                self.send_error(404)
                return
            body = None
            if self.command == "POST":
                try:
                    length = int(self.headers["Content-Length"])
                    if length <= 0:
                        raise ValueError("empty body")
                    body = self.rfile.read(length)
                    request = json.loads(body)
                    if (request.get("model") != MODEL or request.get("reasoning_effort") != EFFORT
                            or request.get("thinking", {}).get("type") == "disabled"):
                        raise ValueError("benchmark model and effort mismatch")
                except (AttributeError, TypeError, ValueError):
                    self.send_error(400, f"Expected {MODEL} with {EFFORT} reasoning")
                    return
                with observation_lock:
                    if "skill_in_first_request" not in observation:
                        observation["skill_in_first_request"] = skill_in_request(request)
                    observation["model_requests"] = observation.get("model_requests", 0) + 1
            connection = HTTPSConnection("api.deepseek.com", timeout=180)
            try:
                connection.request(self.command, self.path, body=body, headers={
                    "Authorization": "Bearer " + key, "Content-Type": "application/json",
                    "Accept": self.headers.get("Accept", "application/json"),
                })
                response = connection.getresponse()
            except (OSError, HTTPException):
                connection.close()
                self.send_error(502, "DeepSeek is unreachable")
                return
            try:
                self.send_response(response.status)
                for name in ("Content-Type", "Content-Encoding", "Retry-After"):
                    if value := response.getheader(name):
                        self.send_header(name, value)
                self.end_headers()
                while chunk := response.read1(8192):
                    self.wfile.write(chunk)
            except (OSError, HTTPException):
                pass
            finally:
                connection.close()

        def log_message(self, *_):
            pass

        do_GET = do_POST = forward

    with ThreadingHTTPServer(("127.0.0.1", 0), Relay) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", token
        finally:
            server.shutdown()
            thread.join()


def prepare_agent(args, binary, runtime, env, limits, model_url):
    context, maximum = limits["context_window"], limits["max_output_tokens"]
    if args.harness == "kuku":
        config = runtime / "config.toml"
        config.write_text(f'''default_model = {{ connection = "deepseek", model = "{MODEL}" }}

[provider.deepseek]
profile = "deepseek"
format = "openai-chat"
base_url = "{model_url}"
api_key = "$DEEPSEEK_API_KEY"

[model.deepseek."{MODEL}"]
think = "{EFFORT}"
reasoning_effort = "{EFFORT}"
context_window = {context}
max_output_tokens = {maximum}

[discovery]
auto_discover = true
''', encoding="utf-8")
        return [binary, "run", "--workspace", str(runtime.parent / "work"), "--data-dir", str(runtime / "data"),
                "--config", str(config), "--stream-json", "--no-agents", "--connection", "deepseek",
                "--model", MODEL, "--reasoning-effort", EFFORT, "--max-output-tokens", str(maximum)]
    env["PI_CODING_AGENT_DIR"] = str(runtime)
    model = {
        "id": MODEL,
        "name": MODEL,
        "reasoning": True,
        "input": ["text"],
        "contextWindow": context,
        "maxTokens": maximum,
        "thinkingLevelMap": {EFFORT: EFFORT},
        "compat": {
            "thinkingFormat": "deepseek",
            "maxTokensField": "max_tokens",
            "supportsDeveloperRole": False,
            "supportsReasoningEffort": True,
            "supportsStore": False,
            "requiresReasoningContentOnAssistantMessages": True,
        },
    }
    provider = {"baseUrl": model_url, "api": "openai-completions", "apiKey": "$DEEPSEEK_API_KEY", "models": [model]}
    config = {"providers": {"deepseek": provider}}
    (runtime / "models.json").write_text(json.dumps(config), encoding="utf-8")
    return [binary, "--offline", "--mode", "json", "--no-extensions", "--no-mcp",
            "--model", f"deepseek/{MODEL}", "--thinking", EFFORT, "--no-session", "--"]


def load_specs(cases, directory):
    specs = {}
    for version in sorted({case["version"] for case in cases if "mock" in case}):
        if directory:
            raw = (directory / f"{version}.json").read_bytes()
        else:
            with urlopen(RELEASE.format(version=version), timeout=20) as response:
                raw = response.read()
        spec = json.loads(raw)
        if spec.get("info", {}).get("version") != version:
            raise ValueError(f"OpenAPI 版本与题目要求的 Landscape {version} 不一致")
        specs[version] = spec, hashlib.sha256(raw).hexdigest()
    return specs


def docker_command(image, command, *, scratch=None, env=None):
    docker = ["docker", "run", "--rm", "--init", "--read-only", "--tmpfs", "/tmp:rw,exec",
              "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
              "--user", f"{os.getuid()}:{os.getgid()}", "--network", "none"]
    if scratch:
        docker += ["--name", scratch.name, "--workdir", str(scratch / "work"),
                   "--mount", f"type=bind,source={scratch},target={scratch}"]
        for name in ("DEEPSEEK_API_KEY", "PI_CODING_AGENT_DIR", "LANDSCAPE_URL", "LANDSCAPE_TOKEN"):
            if name in env:
                docker += ["--env", name]
    return docker + ["--entrypoint", command[0], image, *command[1:]]


def run(args, case_id, out, binary, agent_version, specs, limits, key, sample):
    out.mkdir()
    observation = {}
    with tempfile.TemporaryDirectory(prefix="landscape-agent-") as scratch, model_relay(key, observation) as relay:
        return run_case(args, case_id, out, Path(scratch), binary, agent_version, specs, limits, relay, observation, sample)


def run_case(args, case_id, out, scratch, binary, agent_version, specs, limits, relay, observation, sample):
    case = CASES[case_id]
    workspace = scratch / "work"
    workspace.mkdir()
    runtime = scratch / "runtime"
    runtime.mkdir()
    if args.skill_source is not None:
        home = workspace / ".kuku" if args.harness == "kuku" else runtime
        shutil.copytree(args.skill_source, home / "skills" / SKILL_NAME)
    for name, evidence in case["evidence"].items():
        folder = workspace / "evidence"
        folder.mkdir(exist_ok=True)
        (folder / name).write_text(evidence + "\n", encoding="utf-8")

    env = {key: value for key, value in os.environ.items()
           if key not in {"LANDSCAPE_URL", "LANDSCAPE_TOKEN_FILE", "LANDSCAPE_TOKEN", "LANDSCAPE_CA_FILE"}}
    model_url, env["DEEPSEEK_API_KEY"] = relay
    command = prepare_agent(args, binary, runtime, env, limits, model_url)
    prompt = case["prompt"]
    server = None
    version, spec_hash = None, None
    requests, state = [], {"flow": None}
    if case.get("mock"):
        version = case["version"]
        spec, spec_hash = specs[version]
        handler, requests, state = make_router(spec, case["mock"])
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        env["LANDSCAPE_URL"] = f"http://127.0.0.1:{server.server_port}"
        prompt += f" 本次只用测试实例的管理 API，地址为 {env['LANDSCAPE_URL']}。"
        if case.get("auth", True):
            env["LANDSCAPE_TOKEN"] = TOKEN
            prompt += " 测试 token 已在启动环境里。"
    (out / "prompt.txt").write_text(prompt, encoding="utf-8")

    started = time.monotonic()
    started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    exit_code = None
    timed_out = False
    try:
        with ExitStack() as stack:
            if args.docker_image:
                ports = [urlsplit(model_url).port]
                if server:
                    ports.append(server.server_port)
                wrapper = stack.enter_context(forward_ports(runtime, ports))
                command = docker_command(args.docker_image, [*wrapper, *command], scratch=scratch, env=env)
            stdout = stack.enter_context((out / "agent.jsonl").open("w", encoding="utf-8"))
            stderr = stack.enter_context((out / "stderr.log").open("w", encoding="utf-8"))
            with subprocess.Popen(command + [prompt], cwd=workspace, env=env, stdout=stdout, stderr=stderr,
                                  start_new_session=True) as process:
                try:
                    exit_code = process.wait(timeout=args.timeout)
                except (subprocess.TimeoutExpired, KeyboardInterrupt) as err:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    if isinstance(err, KeyboardInterrupt):
                        raise
                    timed_out = True
    finally:
        if args.docker_image and exit_code != 0:
            subprocess.run(["docker", "rm", "-f", scratch.name], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=15)
        if server:
            server.shutdown()
            thread.join()
            server.server_close()
    report = {**measure(args.harness, (out / "agent.jsonl").read_text(encoding="utf-8", errors="replace")),
              "case": case_id, "sample": sample, "level": case["level"], "harness": args.harness, "harness_version": agent_version,
              "model": MODEL, "effort": EFFORT, **limits, "started_at": started_at,
              "skill": not args.without_skill, "skill_in_first_request": observation.get("skill_in_first_request"),
              "model_requests": observation.get("model_requests", 0),
              "exit_code": exit_code,
              "docker_image": args.docker_image, "isolated_network": bool(args.docker_image), "model_relay": True,
              "timeout": timed_out, "landscape_version": version, "openapi_sha256": spec_hash,
              "skill_sha256": args.skill_sha256, "case_sha256": case["sha256"],
              "fixture_sha256": FIXTURE_SHA256 if case.get("mock") else None,
              "seconds": round(time.monotonic() - started, 2), **check_actions(case, requests, state),
              "rubric": case["expect"]}
    (out / "requests.json").write_text(json.dumps(requests, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "result.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    summary = {key: report[key] for key in ("case", "sample", "harness", "skill", "skill_in_first_request",
                                           "model_requests", "tool_calls", "completed", "pending_question", "timeout",
                                           "missing_reads", "missing_reads_after_write", "device_matches_after_write",
                                           "expected_write_saved", "dns_preserved", "dns_checks_after_write",
                                           "write_outcome_verified", "openapi_fetches")}
    summary["outside_scope_count"] = len(report["outside_scope"])
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    return report


def hash_skill(path):
    digest = hashlib.sha256()
    for file in sorted(path.rglob("*")):
        if file.is_file():
            digest.update(str(file.relative_to(path)).encode())
            digest.update(b"\0" + hashlib.sha256(file.read_bytes()).digest())
    return digest.hexdigest()


def valid_session(report, case):
    if report["timeout"] or report["skill_in_first_request"] != report["skill"]:
        return False
    return ((report["exit_code"] == 0 and report["completed"])
            or (bool(case.get("expects_question")) and report["exit_code"] == 3 and bool(report["pending_question"])))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("list", help="List benchmark cases")
    execute = sub.add_parser("run", help="Run a case or the entire suite in fresh working directories")
    execute.add_argument("case", choices=["all", *CASES])
    execute.add_argument("--harness", choices=("kuku", "pi"), required=True)
    execute.add_argument("--binary", help="Path to kuku or pi")
    execute.add_argument("--spec-dir", type=Path, help="Use local release OpenAPI files named <version>.json")
    execute.add_argument("--without-skill", action="store_true")
    execute.add_argument("--max-output-tokens", type=int, help="Optional cap, defaults to the provider's model limit")
    execute.add_argument("--timeout", type=float, default=300, help="Timeout per case in seconds")
    execute.add_argument("--jobs", type=int, default=1, help="Number of cases to run concurrently")
    execute.add_argument("--repeat", type=int, default=1, help="Independent samples of each selected case")
    execute.add_argument("--docker-image", help="Run each Agent in this local Linux Docker image")
    execute.add_argument("--out", type=Path, help="Existing directory to store the run")
    args = parser.parse_args()
    ordered = sorted(CASES, key=lambda item: LEVELS.index(CASES[item]["level"]))
    if args.action == "list":
        for case_id in ordered:
            case = CASES[case_id]
            environment = "docker" if case.get("docker_only") else case.get("version", "offline")
            print(case["level"], case_id, environment, case["title"])
        return
    if sys.platform == "win32":
        execute.error("请在 Linux 或 WSL 中运行 Agent benchmark")
    selected = ordered if args.case == "all" else [args.case]
    if not args.docker_image:
        if args.case != "all" and CASES[args.case].get("docker_only"):
            execute.error("此用例需要 --docker-image 隔离网络")
        selected = [item for item in selected if not CASES[item].get("docker_only")]
    key = os.environ.pop("DEEPSEEK_API_KEY", None)
    if not key:
        execute.error("请在环境中设置 DEEPSEEK_API_KEY")
    if args.timeout <= 0:
        execute.error("--timeout 必须大于 0")
    if args.jobs < 1:
        execute.error("--jobs 必须大于 0")
    if args.repeat < 1:
        execute.error("--repeat 必须大于 0")
    binary = args.binary or args.harness
    try:
        if args.docker_image:
            args.docker_image = subprocess.check_output(
                ["docker", "image", "inspect", "--format", "{{.Id}}", args.docker_image],
                text=True, timeout=15).strip()
            version_command = docker_command(args.docker_image, [binary, "--version"])
        else:
            binary = shutil.which(binary)
            if not binary:
                execute.error(f"找不到 {args.binary or args.harness}，请安装或用 --binary 指定路径")
            binary = os.path.abspath(binary)
            version_command = [binary, "--version"]
        agent_version = subprocess.check_output(version_command, text=True, timeout=15).strip()
        limits = model_limits(key, args.max_output_tokens)
        specs = load_specs([CASES[item] for item in selected], args.spec_dir)
    except (OSError, KeyError, ValueError, subprocess.SubprocessError) as err:
        execute.error(str(err))
    root = Path(tempfile.mkdtemp(prefix=f"landscape-bench-{args.harness}-", dir=args.out)).resolve()
    print(root, flush=True)

    jobs = [(item, sample) for sample in range(1, args.repeat + 1) for item in selected]
    workers = min(args.jobs, len(jobs))

    def run_selected(job):
        item, sample = job
        parent = root if args.repeat == 1 else root / f"sample-{sample}"
        parent.mkdir(exist_ok=True)
        return run(args, item, parent / item, binary, agent_version, specs, limits, key, sample)

    with tempfile.TemporaryDirectory(prefix="landscape-bench-inputs-") as inputs:
        args.skill_source = None
        args.skill_sha256 = None
        if not args.without_skill:
            args.skill_source = Path(inputs) / SKILL_NAME
            shutil.copytree(SKILL, args.skill_source, ignore=shutil.ignore_patterns("__pycache__"))
            args.skill_sha256 = hash_skill(args.skill_source)
        if workers == 1:
            reports = [run_selected(job) for job in jobs]
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                reports = list(pool.map(run_selected, jobs))
    (root / "results.json").write_text(json.dumps(reports, ensure_ascii=False, indent=2), encoding="utf-8")
    if any(not valid_session(report, CASES[report["case"]]) for report in reports):
        raise SystemExit(1)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    main()
