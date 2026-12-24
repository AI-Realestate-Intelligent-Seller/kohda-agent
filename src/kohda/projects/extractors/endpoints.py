"""Endpoints: an OpenAPI file, Express-style routers (Express, Koa, Hono, Fastify), NestJS, FastAPI and Flask, Django,
Next.js route handlers and API routes, Rails, Go (Gin, Echo, Chi, net/http) and Laravel.

Paths are as written in the file. A router mounted under a prefix in another file (app.use('/api', router)) keeps its
own path here; the profile step corrects it from what Claude reads."""

from __future__ import annotations

import json
import re

import yaml

from kohda.projects.extractors.base import Extractor, ext, join_paths, line_of
from kohda.projects.models import Endpoint

HTTP = ("get", "post", "put", "patch", "delete")
READS = {"GET", "HEAD", "OPTIONS", "ANY"}


def _ep(method: str, path: str, file: str, line: int, framework: str, summary: str = "", inputs: str = "") -> Endpoint:
    m = method.upper()
    return Endpoint(method=m, path=path or "/", file=file, line=line, framework=framework, summary=summary, inputs=inputs,
                    change=m not in READS, source="found")


# ---------------------------------------------------------------- OpenAPI


def _openapi_wants(path: str) -> bool:
    name = path.rsplit("/", 1)[-1].lower()
    return ("openapi" in name or "swagger" in name) and name.endswith((".json", ".yaml", ".yml"))


def _openapi(path: str, text: str) -> list[Endpoint]:
    data = json.loads(text) if path.lower().endswith(".json") else yaml.safe_load(text)
    if not isinstance(data, dict) or not isinstance(data.get("paths"), dict):
        return []
    base = ""
    servers = data.get("servers")
    if isinstance(servers, list) and servers and isinstance(servers[0], dict):
        url = str(servers[0].get("url") or "")
        base = re.sub(r"^[a-z]+://[^/]+", "", url) if url.startswith(("http", "/")) else ""
    base = base or str(data.get("basePath") or "")
    out = []
    for route, ops in data["paths"].items():
        if not isinstance(ops, dict):
            continue
        for method, op in ops.items():
            if method.lower() not in (*HTTP, "head", "options") or not isinstance(op, dict):
                continue
            body = op.get("requestBody") or {}
            params = [p.get("name") for p in op.get("parameters") or [] if isinstance(p, dict) and p.get("name")]
            inputs = ", ".join(params) + (" + a JSON body" if body else "")
            line = line_of(text, max(text.find(f"{route}"), 0))
            out.append(_ep(method, join_paths(base, route), path, line, "OpenAPI",
                           summary=str(op.get("summary") or op.get("operationId") or "")[:200], inputs=inputs.strip(", ")))
    return out


# ---------------------------------------------------------------- JavaScript / TypeScript

JS = ext(".js", ".jsx", ".ts", ".mjs", ".cjs", ".mts", ".cts")
EXPRESS = re.compile(r"\b([A-Za-z_$][\w$]*)\s*\.\s*(get|post|put|patch|delete|all)\s*\(\s*(['\"`])(/[^'\"`]*)\3")
ROUTE_CHAIN = re.compile(r"\.route\(\s*(['\"`])(/[^'\"`]*)\1\s*\)((?:\s*\.\s*(?:get|post|put|patch|delete|all)\s*\()+)")
SKIP_OBJECTS = {"axios", "fetch", "http", "https", "request", "superagent", "ky", "got", "api", "client", "$", "cy", "page",
                "headers", "params", "searchParams", "map", "cache", "store", "localStorage", "sessionStorage", "redis", "res",
                "req", "ctx", "query", "formData", "url", "config", "settings", "env", "process", "window", "document",
                "supabase", "db", "prisma", "knex", "queryClient", "this", "Object", "Reflect", "Map", "WeakMap", "agent"}


def _express(path: str, text: str) -> list[Endpoint]:
    if not re.search(r"\b(express|koa|@koa/router|hono|fastify|Router)\b", text):
        return []
    out = []
    for m in EXPRESS.finditer(text):
        obj, method, route = m.group(1), m.group(2), m.group(4)
        if obj in SKIP_OBJECTS or "${" in route:
            continue
        out.append(_ep("ANY" if method == "all" else method, route, path, line_of(text, m.start()), "Express"))
    for m in ROUTE_CHAIN.finditer(text):
        for method in re.findall(r"\.\s*(get|post|put|patch|delete|all)\s*\(", m.group(3)):
            out.append(_ep("ANY" if method == "all" else method, m.group(2), path, line_of(text, m.start()), "Express"))
    return out


NEST_CONTROLLER = re.compile(r"@Controller\(\s*(?:(['\"`])([^'\"`]*)\1|\{[^}]*path:\s*(['\"`])([^'\"`]*)\3[^}]*\})?\s*\)")
NEST_ROUTE = re.compile(r"@(Get|Post|Put|Patch|Delete|All)\(\s*(?:(['\"`])([^'\"`]*)\2)?\s*\)")


def _nest(path: str, text: str) -> list[Endpoint]:
    c = NEST_CONTROLLER.search(text)
    if not c:
        return []
    prefix = c.group(2) or c.group(4) or ""
    return [_ep("ANY" if m.group(1) == "All" else m.group(1), join_paths(prefix, m.group(3) or ""), path,
                line_of(text, m.start()), "NestJS") for m in NEST_ROUTE.finditer(text)]


def _next_wants(path: str) -> bool:
    p = "/" + path
    return bool(re.search(r"/app/(.+/)?route\.(t|j)sx?$", p) or re.search(r"/pages/api/.+\.(t|j)sx?$", p))


def _next_route(folder: str) -> str:
    parts = []
    for part in folder.split("/"):
        if not part or (part.startswith("(") and part.endswith(")")) or part.startswith("@"):
            continue
        part = re.sub(r"^\[\[?\.\.\.(\w+)\]\]?$", r":\1*", part)
        part = re.sub(r"^\[(\w+)\]$", r":\1", part)
        parts.append(part)
    return "/" + "/".join(parts)


def _next(path: str, text: str) -> list[Endpoint]:
    p = "/" + path
    m = re.search(r"/app/(.*?)/?route\.(t|j)sx?$", p)
    if m:
        route = _next_route(m.group(1))
        methods = re.findall(r"export\s+(?:async\s+)?(?:function|const)\s+(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\b", text)
        return [_ep(meth, route, path, line_of(text, text.find(meth)), "Next.js") for meth in dict.fromkeys(methods)]
    m = re.search(r"/pages(/api/.*?)(/index)?\.(t|j)sx?$", p)
    return [_ep("ANY", _next_route(m.group(1)), path, 1, "Next.js")] if m else []


# ---------------------------------------------------------------- Python

PY_ROUTE = re.compile(r"@\s*([A-Za-z_][\w]*)\s*\.\s*(get|post|put|patch|delete|api_route|route)\s*\(\s*(?:path\s*=\s*)?[rbuf]?(['\"])([^'\"]*)\3([^)]*)\)")
PY_PREFIX = re.compile(r"\b(\w+)\s*=\s*(?:APIRouter|Blueprint)\s*\(([^)]*)\)")


def _python(path: str, text: str) -> list[Endpoint]:
    if not re.search(r"\b(fastapi|flask|APIRouter|Blueprint|starlette)\b", text, re.I):
        return []
    prefixes = {}
    for m in PY_PREFIX.finditer(text):
        found = re.search(r"(?:prefix|url_prefix)\s*=\s*['\"]([^'\"]*)['\"]", m.group(2))
        prefixes[m.group(1)] = found.group(1) if found else ""
    framework = "FastAPI" if re.search(r"\bfastapi\b", text, re.I) else "Flask"
    out = []
    for m in PY_ROUTE.finditer(text):
        obj, kind, route, rest = m.group(1), m.group(2), m.group(4), m.group(5)
        full = join_paths(prefixes.get(obj, ""), route) if route or prefixes.get(obj) else "/"
        if kind in ("route", "api_route"):
            methods = re.findall(r"['\"](GET|POST|PUT|PATCH|DELETE)['\"]", rest, re.I) or ["GET"]
        else:
            methods = [kind]
        out += [_ep(meth, full, path, line_of(text, m.start()), framework) for meth in methods]
    return out


DJANGO = re.compile(r"\b(?:re_)?path\(\s*r?(['\"])([^'\"]*)\1\s*,\s*([\w.]+(?:\.as_view\(\))?)")


def _django(path: str, text: str) -> list[Endpoint]:
    out = []
    for m in DJANGO.finditer(text):
        if m.group(3).startswith("include"):
            continue
        route = "/" + re.sub(r"<(?:\w+:)?(\w+)>", r":\1", m.group(2)).lstrip("^").rstrip("$")
        out.append(_ep("ANY", route, path, line_of(text, m.start()), "Django", summary=f"handled by {m.group(3)}"))
    return out


# ---------------------------------------------------------------- Ruby, Go, PHP

RAILS_VERB = re.compile(r"^\s*(get|post|put|patch|delete)\s+['\"]([^'\"]+)['\"]", re.M)
RAILS_RESOURCES = re.compile(r"^\s*resources?\s+:(\w+)(?:\s*,\s*only:\s*\[([^\]]*)\])?", re.M)
RAILS_ACTIONS = {"index": ("GET", ""), "show": ("GET", "/:id"), "create": ("POST", ""), "update": ("PATCH", "/:id"),
                 "destroy": ("DELETE", "/:id")}


def _rails(path: str, text: str) -> list[Endpoint]:
    out = [_ep(m.group(1), "/" + m.group(2).lstrip("/"), path, line_of(text, m.start()), "Rails") for m in RAILS_VERB.finditer(text)]
    for m in RAILS_RESOURCES.finditer(text):
        only = set(re.findall(r":(\w+)", m.group(2) or "")) or set(RAILS_ACTIONS)
        for action, (method, tail) in RAILS_ACTIONS.items():
            if action in only:
                out.append(_ep(method, f"/{m.group(1)}{tail}", path, line_of(text, m.start()), "Rails", summary=f"{m.group(1)}#{action}"))
    return out


GO_ROUTE = re.compile(r"\.\s*(GET|POST|PUT|PATCH|DELETE|Get|Post|Put|Patch|Delete)\s*\(\s*\"(/[^\"]*)\"")
GO_HANDLE = re.compile(r"\b(?:HandleFunc|Handle)\s*\(\s*\"((?:GET |POST |PUT |PATCH |DELETE )?/[^\"]*)\"")


def _go(path: str, text: str) -> list[Endpoint]:
    out = [_ep(m.group(1), m.group(2), path, line_of(text, m.start()), "Go") for m in GO_ROUTE.finditer(text)]
    for m in GO_HANDLE.finditer(text):
        method, _, route = m.group(1).rpartition(" ")
        out.append(_ep(method or "ANY", route, path, line_of(text, m.start()), "Go"))
    return out


LARAVEL = re.compile(r"Route::(get|post|put|patch|delete|any)\(\s*['\"]([^'\"]+)['\"]")


def _laravel(path: str, text: str) -> list[Endpoint]:
    return [_ep(m.group(1), "/" + m.group(2).lstrip("/"), path, line_of(text, m.start()), "Laravel") for m in LARAVEL.finditer(text)]


EXTRACTORS = [
    Extractor("openapi", _openapi_wants, _openapi),
    Extractor("nextjs", _next_wants, _next),
    Extractor("express", lambda p: JS(p) and not _next_wants(p), _express),
    Extractor("nestjs", ext(".ts"), _nest),
    Extractor("python", ext(".py"), _python),
    Extractor("django", lambda p: p.endswith("urls.py"), _django),
    Extractor("rails", lambda p: p.endswith("config/routes.rb"), _rails),
    Extractor("go", ext(".go"), _go),
    Extractor("laravel", lambda p: p.endswith(".php") and "/routes/" in f"/{p}", _laravel),
]
