"""The map of a repo, made by plain code (no model): its files and languages, package files, frameworks, entry points,
top folders, docs, and where its frontend is."""

from __future__ import annotations

import json
import re
import tomllib
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

LANGUAGES = {
    ".ts": "TypeScript", ".tsx": "TypeScript", ".mts": "TypeScript", ".cts": "TypeScript", ".js": "JavaScript",
    ".jsx": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript", ".py": "Python", ".go": "Go", ".rb": "Ruby",
    ".php": "PHP", ".java": "Java", ".kt": "Kotlin", ".cs": "C#", ".rs": "Rust", ".swift": "Swift", ".dart": "Dart",
    ".vue": "Vue", ".svelte": "Svelte", ".sql": "SQL", ".prisma": "Prisma", ".css": "CSS", ".scss": "CSS", ".html": "HTML",
    ".md": "Markdown", ".mdx": "Markdown", ".yaml": "YAML", ".yml": "YAML", ".json": "JSON", ".toml": "TOML", ".sh": "Shell",
    ".graphql": "GraphQL", ".gql": "GraphQL",
}
CODE_LANGUAGES = {"TypeScript", "JavaScript", "Python", "Go", "Ruby", "PHP", "Java", "Kotlin", "C#", "Rust", "Swift", "Dart",
                  "Vue", "Svelte", "SQL", "Prisma", "GraphQL", "Shell"}
DOC_LANGUAGES = {"Markdown"}
MANIFESTS = ("package.json", "pyproject.toml", "requirements.txt", "Pipfile", "go.mod", "Gemfile", "composer.json", "pom.xml",
             "build.gradle", "build.gradle.kts", "Cargo.toml", "pubspec.yaml")
# dependency name (lower case) → the framework it means
NODE_FRAMEWORKS = {
    "express": "Express", "fastify": "Fastify", "koa": "Koa", "@nestjs/core": "NestJS", "hono": "Hono", "next": "Next.js",
    "react": "React", "vue": "Vue", "svelte": "Svelte", "@sveltejs/kit": "SvelteKit", "@angular/core": "Angular",
    "nuxt": "Nuxt", "@remix-run/react": "Remix", "react-router": "React Router", "react-router-dom": "React Router",
    "vue-router": "Vue Router", "prisma": "Prisma", "@prisma/client": "Prisma", "drizzle-orm": "Drizzle", "typeorm": "TypeORM",
    "sequelize": "Sequelize", "mongoose": "Mongoose", "tailwindcss": "Tailwind", "vite": "Vite", "@supabase/supabase-js": "Supabase",
    "firebase": "Firebase", "graphql": "GraphQL", "@apollo/server": "Apollo", "electron": "Electron", "react-native": "React Native",
    "expo": "Expo",
}
PY_FRAMEWORKS = {"fastapi": "FastAPI", "flask": "Flask", "django": "Django", "djangorestframework": "Django REST",
                 "sqlalchemy": "SQLAlchemy", "pydantic": "Pydantic", "langgraph": "LangGraph", "celery": "Celery",
                 "starlette": "Starlette", "sqlmodel": "SQLModel"}
OTHER_FRAMEWORKS = {"gin-gonic/gin": "Gin", "labstack/echo": "Echo", "go-chi/chi": "Chi", "gofiber/fiber": "Fiber",
                    "rails": "Rails", "sinatra": "Sinatra", "laravel/framework": "Laravel", "symfony/": "Symfony",
                    "spring-boot": "Spring Boot", "actix-web": "Actix", "axum": "Axum", "flutter": "Flutter"}
ENTRY_NAMES = ("main.py", "app.py", "manage.py", "wsgi.py", "asgi.py", "server.ts", "server.js", "index.ts", "index.js",
               "app.ts", "app.js", "main.ts", "main.tsx", "main.js", "main.go", "App.tsx", "App.jsx", "App.vue",
               "config/routes.rb", "routes/web.php", "routes/api.php")
SKIP_PARTS = {"node_modules", ".git", "dist", "build", ".next", "coverage", "vendor", "__pycache__", ".venv", "venv"}


@dataclass(frozen=True)
class RepoFile:
    path: str
    size: int
    language: str

    @property
    def kind(self) -> str:
        if self.language in DOC_LANGUAGES or self.path.lower().endswith(".txt"):
            return "doc"
        if self.language in CODE_LANGUAGES:
            return "code"
        return "config"

    @property
    def is_test(self) -> bool:
        p = self.path.lower()
        return bool(re.search(r"(^|/)(tests?|__tests__|spec|e2e|fixtures?|__mocks__|testdata)/|\.(test|spec)\.[a-z]+$|(^|/)test_[^/]+\.py$", p))

    @property
    def is_generated(self) -> bool:
        p = self.path.lower()
        return bool(re.search(r"(\.generated\.|\.gen\.|_pb2\.py$|\.pb\.go$|(^|/)generated/|(^|/)migrations/meta/|\.d\.ts$)", p))


@dataclass
class RepoMap:
    root: Path
    files: list[RepoFile] = field(default_factory=list)
    languages: list[dict] = field(default_factory=list)
    manifests: list[str] = field(default_factory=list)
    frameworks: list[str] = field(default_factory=list)
    entry_points: list[str] = field(default_factory=list)
    folders: list[dict] = field(default_factory=list)
    docs: list[str] = field(default_factory=list)
    deps: set[str] = field(default_factory=set)  # every package the package files name, lower case
    frontend_roots: list[str] = field(default_factory=list)  # folders (relative, "" = the top) that look like a web frontend

    def by_path(self) -> dict[str, RepoFile]:
        return {f.path: f for f in self.files}

    def describe(self) -> str:
        langs = ", ".join(f"{lang['name']} ({lang['files']})" for lang in self.languages[:6]) or "none found"
        return (f"{len(self.files)} text files. Languages: {langs}. Frameworks: {', '.join(self.frameworks) or 'none detected'}."
                f" Package files: {', '.join(self.manifests[:12]) or 'none'}. Entry points: {', '.join(self.entry_points[:12]) or 'none found'}."
                f" Top folders: {', '.join(f'{f['path']}/ ({f['files']})' for f in self.folders[:15]) or 'none'}.")


def _language(path: str) -> str:
    name = path.rsplit("/", 1)[-1]
    if name == "Dockerfile":
        return "Docker"
    return LANGUAGES.get(Path(name).suffix.lower(), "")


def _deps(path: Path) -> set[str]:
    """Dependency names from one package file (lower case). Unreadable → empty."""
    text = path.read_text(encoding="utf-8", errors="replace")
    name = path.name
    try:
        if name == "package.json":
            data = json.loads(text)
            return {k.lower() for key in ("dependencies", "devDependencies", "peerDependencies") for k in (data.get(key) or {})}
        if name == "pyproject.toml":
            data = tomllib.loads(text)
            raw = list((data.get("project") or {}).get("dependencies") or [])
            raw += list(((data.get("tool") or {}).get("poetry") or {}).get("dependencies") or {})
            for group in ((data.get("dependency-groups") or {}).values()):
                raw += [g for g in group if isinstance(g, str)]
            return {re.split(r"[\s<>=!~\[;]", d.strip(), maxsplit=1)[0].lower() for d in raw if isinstance(d, str) and d.strip()}
        if name in ("requirements.txt", "Pipfile"):
            return {re.split(r"[\s<>=!~\[;]", line.strip(), maxsplit=1)[0].lower() for line in text.splitlines()
                    if line.strip() and not line.strip().startswith(("#", "-", "["))}
        return {text.lower()}  # others: matched by substring below
    except (ValueError, tomllib.TOMLDecodeError, AttributeError, TypeError):
        return set()


def map_repo(root: Path) -> RepoMap:
    m = RepoMap(root=root)
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        if SKIP_PARTS.intersection(rel.split("/")):
            continue
        m.files.append(RepoFile(rel, path.stat().st_size, _language(rel)))

    counts = Counter(f.language for f in m.files if f.language in CODE_LANGUAGES)
    total = sum(counts.values()) or 1
    m.languages = [{"name": lang, "files": n, "share": round(n / total, 3)} for lang, n in counts.most_common()]

    frameworks: list[str] = []
    for f in m.files:
        name = f.path.rsplit("/", 1)[-1]
        if name not in MANIFESTS or f.path.count("/") > 3:
            continue
        m.manifests.append(f.path)
        deps = _deps(root / f.path)
        m.deps |= deps
        if name == "package.json":
            found = [NODE_FRAMEWORKS[d] for d in deps if d in NODE_FRAMEWORKS]
            if {"react", "vue", "svelte", "@angular/core", "next"} & deps:
                folder = f.path.rsplit("/", 1)[0] if "/" in f.path else ""
                m.frontend_roots.append(folder)
        elif name in ("pyproject.toml", "requirements.txt", "Pipfile"):
            found = [PY_FRAMEWORKS[d] for d in deps if d in PY_FRAMEWORKS]
        else:
            blob = " ".join(deps)
            found = [fw for key, fw in OTHER_FRAMEWORKS.items() if key in blob]
        frameworks += [fw for fw in sorted(found) if fw not in frameworks]
    m.frameworks = frameworks

    m.entry_points = [f.path for f in m.files if not f.is_test and (f.path.rsplit("/", 1)[-1] in ENTRY_NAMES or f.path in ENTRY_NAMES)
                      and f.path.count("/") <= 3][:30]
    tops = Counter(f.path.split("/", 1)[0] for f in m.files if "/" in f.path)
    m.folders = [{"path": p, "files": n} for p, n in tops.most_common(30)]
    m.docs = [f.path for f in m.files if f.kind == "doc" and (f.path.count("/") <= 2 or "/docs/" in f"/{f.path}")][:60]
    return m
