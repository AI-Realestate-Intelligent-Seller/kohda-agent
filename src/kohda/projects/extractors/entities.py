"""Data models: Prisma, SQL migrations (CREATE TABLE), Drizzle, TypeORM, Mongoose, Django, SQLAlchemy and SQLModel,
Rails schema.rb."""

from __future__ import annotations

import re

from kohda.projects.extractors.base import Extractor, ext, line_of
from kohda.projects.models import Entity

MAX_FIELDS = 40


def _entity(name: str, fields: list[str], file: str, line: int) -> Entity:
    return Entity(name=name, fields=[f for f in dict.fromkeys(fields) if f][:MAX_FIELDS], file=file, line=line, source="found")


def _block(text: str, open_at: int, opener: str = "{", closer: str = "}") -> str:
    """The text inside the brackets that open at open_at (nesting counted)."""
    depth, i = 0, open_at
    while i < len(text):
        if text[i] == opener:
            depth += 1
        elif text[i] == closer:
            depth -= 1
            if depth == 0:
                return text[open_at + 1:i]
        i += 1
    return text[open_at + 1:]


PRISMA = re.compile(r"^\s*model\s+(\w+)\s*\{", re.M)


def _prisma(path: str, text: str) -> list[Entity]:
    out = []
    for m in PRISMA.finditer(text):
        body = _block(text, m.end() - 1)
        fields = [line.split()[0] for line in body.splitlines() if line.strip() and not line.strip().startswith(("//", "@@"))]
        out.append(_entity(m.group(1), fields, path, line_of(text, m.start())))
    return out


SQL_TABLE = re.compile(r"create\s+table\s+(?:if\s+not\s+exists\s+)?([\w.\"]+)\s*\(", re.I)
SQL_SKIP = {"constraint", "primary", "foreign", "unique", "check", "exclude", "key", "index", "like"}


def _sql(path: str, text: str) -> list[Entity]:
    out = []
    for m in SQL_TABLE.finditer(text):
        body = _block(text, m.end() - 1, "(", ")")
        fields = []
        for part in re.split(r",\s*\n|,(?![^()]*\))", body):
            word = part.strip().split(maxsplit=1)[0].strip('"') if part.strip() else ""
            if word and word.lower() not in SQL_SKIP and not word.startswith("--"):
                fields.append(word)
        out.append(_entity(m.group(1).replace('"', "").split(".")[-1], fields, path, line_of(text, m.start())))
    return out


DRIZZLE = re.compile(r"\b(?:pgTable|mysqlTable|sqliteTable|[a-z]\w*\.table)\(\s*['\"`](\w+)['\"`]\s*,\s*\{")


def _drizzle(path: str, text: str) -> list[Entity]:
    if "drizzle-orm" not in text:
        return []
    out = []
    for m in DRIZZLE.finditer(text):
        body = _block(text, m.end() - 1)
        fields = re.findall(r"^\s*(\w+)\s*:", body, re.M)
        out.append(_entity(m.group(1), fields, path, line_of(text, m.start())))
    return out


TYPEORM = re.compile(r"@Entity\([^)]*\)\s*(?:export\s+)?class\s+(\w+)")


def _typeorm(path: str, text: str) -> list[Entity]:
    out = []
    for m in TYPEORM.finditer(text):
        open_at = text.find("{", m.end())
        body = _block(text, open_at) if open_at >= 0 else ""
        fields = re.findall(r"@(?:\w*Column|PrimaryGeneratedColumn|ManyToOne|OneToMany|ManyToMany|OneToOne)\([^)]*\)\s*(\w+)", body)
        out.append(_entity(m.group(1), fields, path, line_of(text, m.start())))
    return out


MONGOOSE = re.compile(r"\b(?:mongoose\.)?model\(\s*['\"`](\w+)['\"`]")


def _mongoose(path: str, text: str) -> list[Entity]:
    if "mongoose" not in text:
        return []
    out = []
    for m in MONGOOSE.finditer(text):
        schema = re.search(r"new\s+(?:mongoose\.)?Schema\(\s*\{", text)
        fields = re.findall(r"^\s{2,4}(\w+)\s*:", _block(text, schema.end() - 1), re.M) if schema else []
        out.append(_entity(m.group(1), fields, path, line_of(text, m.start())))
    return out


PY_CLASS = re.compile(r"^class\s+(\w+)\s*\(([^)]*)\)\s*:", re.M)


def _python_models(path: str, text: str) -> list[Entity]:
    if not re.search(r"\b(django\.db|sqlalchemy|sqlmodel|models\.Model|DeclarativeBase|declarative_base)\b", text):
        return []
    out = []
    for m in PY_CLASS.finditer(text):
        bases = m.group(2)
        if not re.search(r"(models\.Model|\bBase\b|DeclarativeBase|SQLModel.*table\s*=\s*True|\bModel\b)", bases):
            continue
        nxt = PY_CLASS.search(text, m.end())
        body = text[m.end(): nxt.start() if nxt else len(text)]
        fields = re.findall(r"^\s{4}(\w+)\s*(?::[^=\n]*)?=\s*(?:models\.\w+|Column|mapped_column|relationship|Field)\b", body, re.M)
        fields += re.findall(r"^\s{4}(\w+)\s*:\s*Mapped\[", body, re.M)
        out.append(_entity(m.group(1), fields, path, line_of(text, m.start())))
    return out


RAILS_TABLE = re.compile(r'create_table\s+"(\w+)"')


def _rails_schema(path: str, text: str) -> list[Entity]:
    out = []
    for m in RAILS_TABLE.finditer(text):
        end = text.find("\n  end", m.end())
        fields = re.findall(r't\.\w+\s+"(\w+)"', text[m.end(): end if end > 0 else len(text)])
        out.append(_entity(m.group(1), fields, path, line_of(text, m.start())))
    return out


JS_TS = ext(".ts", ".js", ".mjs", ".cjs", ".mts")

EXTRACTORS = [
    Extractor("prisma", ext(".prisma"), _prisma),
    Extractor("sql", ext(".sql"), _sql),
    Extractor("drizzle", JS_TS, _drizzle),
    Extractor("typeorm", ext(".ts"), _typeorm),
    Extractor("mongoose", JS_TS, _mongoose),
    Extractor("python-models", ext(".py"), _python_models),
    Extractor("rails-schema", lambda p: p.endswith("db/schema.rb"), _rails_schema),
]
