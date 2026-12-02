import { X509Certificate } from 'node:crypto';
import { closeSync, openSync, readFileSync, unlinkSync, writeFileSync } from 'node:fs';
import http from 'node:http';
import https from 'node:https';
import { isIP } from 'node:net';
import { urlToHttpOptions } from 'node:url';
import { parseArgs } from 'node:util';

const usage = `node landscape-api.mjs [options] info | spec | search [text ...] | describe ID [ID ...] | call ID | inspect lan|dns|wan [topic ...]
  --url URL            管理站点基址，默认读取 LANDSCAPE_URL
  --spec FILE          使用指定的 OpenAPI JSON
  --token-file FILE    Bearer token 或登录响应，默认读取 LANDSCAPE_TOKEN_FILE 或 LANDSCAPE_TOKEN
  --ca FILE            CA 证书（PEM），默认读取 LANDSCAPE_CA_FILE
  --request-only       describe 只显示请求所需字段和引用
  --match TEXT         inspect lan 按设备名、地址、MAC 或接口筛选
  --path KEY=VALUE     路径参数，可重复
  --query KEY=VALUE    查询参数，可重复
  --body FILE          JSON 请求体，- 从标准输入读取
  --json JSON          直接传入 JSON（用于非敏感字段）
  --raw FILE           原始请求体，- 从标准输入读取
  --content-type TYPE  --raw 的 Content-Type
  --output FILE        将响应写到新文件，默认输出原始响应
`;

const methods = ['get', 'put', 'post', 'delete', 'options', 'head', 'patch', 'trace'];
const requestOptions = ['path', 'query', 'body', 'json', 'raw', 'content-type', 'output'];
const privateResponses = new Set([
  'login_handler', 'export_init_config',
  'list_wan_links', 'get_wan_link', 'create_wan_link', 'update_wan_link',
  'get_wifi_service_config',
  'list_gateway_rules', 'get_gateway_rule', 'create_gateway_rule',
  'list_certs', 'get_cert', 'create_cert', 'cancel_cert', 'issue_cert', 'renew_cert', 'revoke_cert',
  'list_cert_accounts', 'get_cert_account', 'create_cert_account', 'register_cert_account',
  'verify_cert_account', 'deactivate_cert_account',
  'list_provider_profiles', 'get_provider_profile', 'create_provider_profile', 'update_provider_profile',
]);
const stringOption = { type: 'string' };
const pairOption = { type: 'string', multiple: true };
const checks = {
  lan: ['get_lan_devices'],
  dns: ['get_dns_service_status', 'get_dns_upstreams', 'get_dns_flow_statuses'],
  wan: ['get_all_wan_link_status', 'get_routing_status', 'list_wan_links'],
};

function parseSpec(body) {
  const input = body.toString('utf8').replace(/^\uFEFF/, '').trim();
  let source = input;
  if (!input.startsWith('{')) {
    const scripts = input.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script\s*>/gi);
    const script = [...scripts].find(([, attrs]) => /\sid\s*=\s*(["'])api-reference\1/i.test(attrs));
    if (!script) throw new Error('找不到实例内嵌的 OpenAPI。可用 --spec 指定该版本的规范');
    source = script[2];
  }
  const spec = JSON.parse(source);
  if (typeof spec?.openapi !== 'string' || !spec.paths || typeof spec.paths !== 'object' || Array.isArray(spec.paths)) {
    throw new Error('响应缺少 OpenAPI 版本或 paths');
  }
  return spec;
}

function operations(spec) {
  return Object.entries(spec.paths).flatMap(([path, item]) =>
    methods.filter((method) => item?.[method]?.operationId)
      .map((method) => ({ path, method: method.toUpperCase(), item, operation: item[method] })));
}

function searchOperations(rows, query) {
  const text = query.toLowerCase();
  return rows.filter(({ method, path, operation }) =>
    [method, path, operation.operationId, operation.summary, operation.description, ...(operation.tags ?? [])]
      .some((part) => part?.toLowerCase().includes(text)))
    .map(({ method, path, operation }) =>
      ({ method, path, operationId: operation.operationId, tags: operation.tags ?? [], summary: operation.summary ?? '' }));
}

function operationRow(rows, operationId) {
  const matches = rows.filter(({ operation }) => operation.operationId === operationId);
  if (matches.length !== 1) throw new Error(matches.length ? `operationId 重复 ${operationId}` : `规范中找不到 operationId ${operationId}`);
  return matches[0];
}

function reference(spec, ref) {
  if (!ref.startsWith('#/')) throw new Error(`只支持规范内的引用 ${ref}`);
  let current = spec;
  for (const segment of decodeURIComponent(ref.slice(2)).split('/')) {
    const key = segment.replaceAll('~1', '/').replaceAll('~0', '~');
    if (!current || !Object.hasOwn(current, key)) throw new Error(`规范缺少引用 ${ref}`);
    current = current[key];
  }
  return current;
}

function dereference(spec, value) {
  const visited = new Set();
  while (value?.$ref) {
    const ref = value.$ref;
    if (visited.has(ref)) throw new Error(`循环引用 ${ref}`);
    visited.add(ref);
    value = reference(spec, ref);
  }
  return value;
}

function parameters(spec, item, operation) {
  const result = new Map();
  for (const entry of [...(item.parameters ?? []), ...(operation.parameters ?? [])]) {
    const param = dereference(spec, entry);
    result.set(`${param.in}:${param.name}`, param);
  }
  return [...result.values()];
}

function describe(spec, row, requestOnly, references) {
  const definition = requestOnly ? {
    operationId: row.operation.operationId, requestBody: row.operation.requestBody,
  } : row.operation;
  const operation = { ...definition, parameters: parameters(spec, row.item, row.operation) };
  const security = Object.hasOwn(row.operation, 'security') ? row.operation.security : spec.security;
  if (security != null) operation.security = security;

  function collect(value) {
    if (!value || typeof value !== 'object') return;
    if (typeof value.$ref === 'string' && value.$ref.startsWith('#/') && !Object.hasOwn(references, value.$ref)) {
      references[value.$ref] = reference(spec, value.$ref);
      collect(references[value.$ref]);
    }
    Object.values(value).forEach(collect);
  }
  collect(operation);
  return { method: row.method, path: row.path, operation };
}

function pairs(entries = []) {
  return entries.map((entry) => {
    const split = entry.indexOf('=');
    if (split < 1) throw new Error(`参数需要 KEY=VALUE 格式，收到 ${entry.split('=')[0]}`);
    return [entry.slice(0, split), entry.slice(split + 1)];
  });
}

function percentEncode(value) {
  return encodeURIComponent(value).replace(/[!'()*]/g, (char) => '%' + char.charCodeAt(0).toString(16).toUpperCase());
}

function endpoint(spec, row, args) {
  const params = parameters(spec, row.item, row.operation);
  const pathArgs = pairs(args.path);
  const pathValues = new Map(pathArgs);
  const query = pairs(args.query);
  if (pathValues.size !== pathArgs.length) throw new Error('路径参数重复');
  for (const [where, values] of [['path', pathArgs], ['query', query]]) {
    for (const [name] of values) {
      if (!params.some((param) => param.in === where && param.name === name)) throw new Error(`未知的 ${where} 参数 ${name}`);
    }
    for (const param of params.filter((param) => param.in === where && param.required)) {
      if (!values.some(([name]) => name === param.name)) throw new Error(`缺少 ${where} 参数 ${param.name}`);
    }
  }
  const path = row.path.replace(/\{([^{}]+)\}/g, (_, name) => {
    const value = pathValues.get(name);
    if (value === undefined || ['', '.', '..'].includes(value)) throw new Error(`路径参数 ${name} 无效`);
    return percentEncode(value);
  });
  if (!path.startsWith('/') || path.startsWith('//') || /[\\?#{}\s\x00-\x1f]/.test(path)
      || path.split('/').some((segment) => /^(\.|%2e){1,2}$/i.test(segment))) {
    throw new Error('规范给出的路由路径无效');
  }
  return query.length ? `${path}?${query.map(([key, value]) => `${percentEncode(key)}=${percentEncode(value)}`).join('&')}` : path;
}

function requestBody(spec, operation, args) {
  const declaration = dereference(spec, operation.requestBody);
  if (['body', 'json', 'raw'].filter((key) => args[key] !== undefined).length > 1) {
    throw new Error('--body、--json 和 --raw 只能选一种');
  }
  if ((args.raw !== undefined) !== (args['content-type'] !== undefined)) throw new Error('--raw 和 --content-type 需要一起使用');
  const file = args.body ?? args.raw;
  if (file === undefined && args.json === undefined) {
    if (declaration?.required) throw new Error('该操作需要请求体');
    return {};
  }
  const contentType = args['content-type'] ?? 'application/json';
  const media = contentType.split(';', 1)[0].trim().toLowerCase();
  if (declaration?.content && !Object.hasOwn(declaration.content, media)) throw new Error(`规范未声明请求类型 ${media}`);
  const body = args.json === undefined ? readFileSync(file === '-' ? 0 : file) : Buffer.from(args.json);
  if (args.raw === undefined) {
    try {
      JSON.parse(new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(body));
    } catch {
      throw new Error('JSON 格式无效');
    }
  }
  return { contentType, body };
}

function managementUrl(input) {
  if (!input || /[\\\s\x00-\x1f]/.test(input)) throw new Error('请通过 --url 或 LANDSCAPE_URL 指定管理地址');
  const url = new URL(input);
  if (!/^https?:\/\/[^/]/i.test(input) || url.username || url.password || /[?#]/.test(input)) {
    throw new Error('管理地址须使用 HTTP(S) 且只包含主机、端口和可选路径前缀');
  }
  return url;
}

function connection(args) {
  const url = managementUrl(args.url ?? process.env.LANDSCAPE_URL);
  const caFile = args.ca ?? process.env.LANDSCAPE_CA_FILE;
  const ca = url.protocol === 'https:' && caFile ? readFileSync(caFile) : undefined;
  return { url, prefix: url.pathname.replace(/\/+$/, ''), headers: { Accept: '*/*' }, ca };
}

function authorize(conn, args) {
  const file = args['token-file'] || process.env.LANDSCAPE_TOKEN_FILE;
  let token = process.env.LANDSCAPE_TOKEN;
  if (!file && !token) return;
  if (!args['token-file']) {
    const configured = process.env.LANDSCAPE_URL;
    if (!configured) throw new Error('环境凭据未绑定管理地址，请设置 LANDSCAPE_URL 或使用 --token-file');
    if (args.url && conn.url.href.replace(/\/+$/, '') !== managementUrl(configured).href.replace(/\/+$/, '')) {
      throw new Error('管理地址已更改，请用 --token-file 指定该实例的凭据');
    }
  }
  if (file) {
    token = readFileSync(file, 'utf8').trim();
    if (token.startsWith('{')) {
      try {
        token = JSON.parse(token)?.data?.token;
      } catch {
        throw new Error('凭据文件中的 Bearer token 无效');
      }
    }
  }
  if (typeof token !== 'string' || !token || /[^A-Za-z0-9._~+/=-]/.test(token)) throw new Error('Bearer token 格式无效');
  conn.headers.Authorization = `Bearer ${token}`;
}

function request(conn, method, route, payload = {}) {
  const headers = { ...conn.headers };
  if (payload.body) {
    headers['Content-Type'] = payload.contentType;
    headers['Content-Length'] = payload.body.length;
  }
  const { protocol, hostname, port } = urlToHttpOptions(conn.url);
  const client = protocol === 'https:' ? https : http;
  const options = { protocol, hostname, port, method, path: conn.prefix + route, headers, ca: conn.ca, timeout: 30_000 };
  if (client === https && isIP(hostname) === 6) {
    // Some Node.js versions apply DNS name normalization to IPv6 literals.
    options.checkServerIdentity = (_, certificate) => {
      if (!new X509Certificate(certificate.raw).checkIP(hostname)) {
        return new Error(`TLS 证书未覆盖 IPv6 地址 ${hostname}`);
      }
    };
  }
  return new Promise((resolve, reject) => {
    const req = client.request(options, (res) => {
      const parts = [];
      res.on('data', (chunk) => parts.push(chunk));
      res.on('error', reject);
      res.on('end', () => {
        const body = Buffer.concat(parts);
        if (res.statusCode < 200 || res.statusCode >= 300) {
          let error = `HTTP ${res.statusCode} (${method} ${route.split('?')[0]})`;
          let errorId;
          try {
            errorId = JSON.parse(body.subarray(0, 8192))?.error_id;
          } catch {
            // An HTTP gateway can return a non-JSON error page.
          }
          if (typeof errorId === 'string' && errorId.length && errorId.length <= 128 && !/[^A-Za-z0-9_.-]/.test(errorId)) {
            error += ` error_id=${errorId}`;
          }
          reject(new Error(error));
          return;
        }
        resolve(body);
      });
    });
    req.on('timeout', () => req.destroy(new Error('HTTP 请求超时')));
    req.on('error', reject);
    req.end(payload.body);
  });
}

function record(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function recordList(value) {
  return Array.isArray(value) && value.every(record);
}

function canonicalAddress(value) {
  if (typeof value !== 'string') return null;
  const address = value.trim();
  const family = isIP(address);
  if (family === 6) return new URL(`http://[${address.split('%')[0]}]`).hostname;
  return family === 4 ? address : null;
}

function inspectData(operation, data, match) {
  if (operation === 'get_dns_service_status') {
    if (!record(data)) throw new Error('invalid_data');
    const state = data.phase || data.t;
    const failed = data.failed_flows ?? null;
    if (typeof state !== 'string' || !state || (failed !== null && (!Number.isInteger(failed) || failed < 0))) {
      throw new Error('invalid_data');
    }
    return { state, failed_flows: failed };
  }
  if (operation === 'get_all_wan_link_status') {
    if (!record(data) || Object.values(data).some((link) =>
      !record(link) || typeof link.state !== 'string' || (link.session != null && !record(link.session)))) {
      throw new Error('invalid_data');
    }
    return Object.fromEntries(Object.entries(data).map(([id, link]) => [id, {
      state: link.state, session: link.session?.t ?? null,
    }]));
  }
  if (operation === 'get_routing_status') {
    if (!record(data)) throw new Error('invalid_data');
    const families = ['ipv4_wan', 'ipv6_wan'].filter((family) => Object.hasOwn(data, family));
    if (!families.length || families.some((family) => !recordList(data[family]) || data[family].some((link) =>
      !record(link.info) || typeof link.info.default_route !== 'boolean'))) throw new Error('invalid_data');
    return Object.fromEntries(families
      .map((family) => [family, data[family].filter((link) => link.info.default_route === true)
        .map(({ info, owner, health }) => ({ owner: owner ?? null, iface: info.iface_name ?? null,
          ifindex: info.ifindex ?? null, address: info.iface_ip ?? null,
          gateway: info.gateway_ip ?? null, health: health ?? null }))]));
  }
  if (!recordList(data)) throw new Error('invalid_data');
  if (operation === 'get_dns_upstreams') {
    if (data.some((upstream) => !record(upstream.mode))) throw new Error('invalid_data');
    return { total: data.length, upstreams: data.map(({ id, name, mode }) => ({
      id: id ?? null, name: name ?? null, protocol: mode.t ?? null,
    })) };
  }
  if (operation === 'get_dns_flow_statuses') {
    return data.map(({ flow_id, phase }) => ({ flow_id: flow_id ?? null, state: phase ?? null }));
  }
  if (operation === 'list_wan_links') {
    if (data.some((link) => (link.kind != null && !record(link.kind)) || (link.v4 != null && !record(link.v4)) ||
      (link.v4?.model != null && !record(link.v4.model)))) throw new Error('invalid_data');
    return data.map((link) => ({ id: link.id ?? null, name: link.name ?? null, iface: link.attach_iface_name ?? null,
      kind: link.kind?.t ?? null, ipv4_mode: link.v4?.model?.t ?? null }));
  }
  const result = { total: data.length, online: data.filter((device) => device.online === true).length };
  if (data.some((device) => (Object.hasOwn(device, 'ipv6_addrs') && !recordList(device.ipv6_addrs)) ||
    (device.ipv4 != null && !record(device.ipv4)))) throw new Error('invalid_data');
  const devices = data.map((device) => ({ entry_id: device.entry_id ?? null, device_id: device.device_id ?? null,
    name: device.display_name ?? null, hostname: device.hostname ?? null,
    iface: device.iface_name ?? null, mac: device.mac ?? null, ipv4: device.ipv4?.ip ?? null, online: device.online ?? null,
    ipv6: (device.ipv6_addrs ?? []).map((entry) => entry.ip).filter((ip) => typeof ip === 'string') }));
  if (!match) return { ...result, devices };
  const address = canonicalAddress(match);
  if (address !== null) {
    result.matches = devices.filter((device) => [device.ipv4, ...device.ipv6].some((ip) => canonicalAddress(ip) === address));
  } else {
    const filter = match.toLowerCase();
    result.matches = devices.filter((device) => [...Object.values(device), ...device.ipv6]
      .some((value) => typeof value === 'string' && value.toLowerCase().includes(filter)));
  }
  return result;
}

async function inspect(spec, rows, conn, args, topic) {
  const results = {};
  for (const operation of checks[topic]) {
    const matches = rows.filter((row) => row.operation.operationId === operation);
    if (matches.length !== 1 || matches[0].method !== 'GET') {
      results[operation] = { status: 'unavailable' };
      continue;
    }
    try {
      const route = endpoint(spec, matches[0], args);
      const response = JSON.parse(await request(conn, 'GET', route));
      if (!record(response)) throw new Error('invalid_data');
      results[operation] = response.error_id || response.data == null
        ? { status: 'error', error: response.error_id || 'missing_data' }
        : { status: 'ok', data: inspectData(operation, response.data, args.match) };
    } catch (error) {
      results[operation] = { status: 'error', error: error instanceof SyntaxError ? 'JSON 格式无效' : error.message };
    }
  }
  return results;
}

async function main() {
  const { values: args, positionals: [command, argument, ...extra] } = parseArgs({
    allowPositionals: true,
    options: {
      help: { type: 'boolean', short: 'h' }, url: stringOption, spec: stringOption,
      'token-file': stringOption, ca: stringOption, path: pairOption, query: pairOption,
      body: stringOption, json: stringOption, raw: stringOption, 'content-type': stringOption, output: stringOption,
      'request-only': { type: 'boolean' },
      match: stringOption,
    },
  });
  if (args.help) return process.stdout.write(usage);
  if (!['info', 'spec', 'search', 'describe', 'call', 'inspect'].includes(command) ||
      (!['search', 'describe', 'inspect'].includes(command) && extra.length) ||
      (['info', 'spec'].includes(command) && argument !== undefined) || (['describe', 'call'].includes(command) && !argument)) {
    throw new Error('用 --help 查看 info、spec、search、describe、call 的用法');
  }
  if (command !== 'call' && requestOptions.some((key) => args[key] !== undefined)) throw new Error('请求选项只用于 call');
  if (args['request-only'] && command !== 'describe') throw new Error('--request-only 只用于 describe');
  const topics = [argument, ...extra];
  if (command === 'inspect' && (topics.some((topic) => !Object.hasOwn(checks, topic)) || new Set(topics).size !== topics.length)) {
    throw new Error('inspect 可选不重复的 lan、dns、wan');
  }
  if (args.match !== undefined && !(command === 'inspect' && topics.includes('lan'))) throw new Error('--match 只用于 inspect lan');

  const conn = ['call', 'inspect'].includes(command) || args.spec === undefined ? connection(args) : null;
  const spec = parseSpec(args.spec !== undefined ? readFileSync(args.spec) : await request(conn, 'GET', '/api/docs'));
  const print = (value) => console.log(JSON.stringify(value, null, 2));
  if (command === 'spec') return print(spec);
  const rows = operations(spec);
  if (command === 'inspect') {
    authorize(conn, args);
    const output = { version: spec.info?.version ?? null };
    if (extra.length) {
      output.results = [];
      for (const topic of topics) output.results.push({ topic, checks: await inspect(spec, rows, conn, args, topic) });
    } else {
      output.checks = await inspect(spec, rows, conn, args, argument);
    }
    return console.log(JSON.stringify(output));
  }
  if (command === 'info') return print({ version: spec.info?.version ?? null, openapi: spec.openapi, operations: rows.length });
  if (command === 'search') {
    const version = spec.info?.version ?? null;
    if (!extra.length) return console.log(JSON.stringify({ version, operations: searchOperations(rows, argument ?? '') }));
    const results = [argument, ...extra].map((query) => ({ query, operations: searchOperations(rows, query) }));
    return console.log(JSON.stringify({ version, results }));
  }
  if (command === 'describe') {
    const references = Object.create(null);
    const results = [argument, ...extra].map((id) => describe(spec, operationRow(rows, id), args['request-only'], references));
    const body = extra.length ? { results } : results[0];
    return print({ version: spec.info?.version ?? null, ...body, references });
  }

  const row = operationRow(rows, argument);
  if (privateResponses.has(argument) && !args.output) throw new Error('该操作可能返回敏感配置或凭据，请用 --output 指定本机新文件');
  if (argument !== 'login_handler' && !(Array.isArray(row.operation.security) && !row.operation.security.length)) authorize(conn, args);
  const route = endpoint(spec, row, args);
  const payload = requestBody(spec, row.operation, args);
  if (!args.output) return process.stdout.write(await request(conn, row.method, route, payload));
  let fd;
  try {
    fd = openSync(args.output, 'wx', 0o600);
  } catch (error) {
    if (error.code === 'EEXIST') throw new Error('--output 文件已存在');
    throw error;
  }
  let saved = false;
  try {
    writeFileSync(fd, await request(conn, row.method, route, payload));
    saved = true;
  } finally {
    closeSync(fd);
    if (!saved) unlinkSync(args.output);
  }
}

main().catch((error) => {
  console.error(error instanceof SyntaxError ? 'JSON 格式无效' : error.message);
  process.exitCode = 1;
});
