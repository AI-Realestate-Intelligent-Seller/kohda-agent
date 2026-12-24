"""A small to-do app as a GitHub archive, a fake GitHub that serves it, and the profile Claude would write for it."""

from __future__ import annotations

import io
import tarfile
from pathlib import Path

from fakes import ai, call

from kohda.projects.github_source import RepoInfo, RepoRef, SourceError

SHA = "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678"

TODO_APP: dict[str, str | bytes] = {
    "README.md": "# Todo\n\nA to-do list app for small teams: lists, tasks with due dates, and reminders.\n",
    "package.json": '{"name": "todo", "workspaces": ["server", "web"], "devDependencies": {"prisma": "^6"}}',
    "server/package.json": '{"dependencies": {"express": "^5", "@prisma/client": "^6"}}',
    "server/src/app.ts": "import express from 'express';\nimport tasks from './routes/tasks';\nconst app = express();\n"
                         "app.use('/api/tasks', tasks);\nexport default app;\n",
    "server/src/routes/tasks.ts": "import { Router } from 'express';\nconst router = Router();\n\n"
                                  "router.get('/', listTasks);\nrouter.post('/', createTask);\nrouter.delete('/:id', deleteTask);\n\n"
                                  "export async function createTask(req, res) {\n  // createTask saves a task with its due date\n"
                                  "  res.json(await db.task.create({ data: req.body }));\n}\nexport default router;\n",
    "server/src/config.ts": 'export const apiKey = "sk-ant-abcdefghijklmnopqrstuvwxyz";\nexport const port = 4000;\n',
    "prisma/schema.prisma": "model Task {\n  id String @id\n  title String\n  dueAt DateTime?\n  listId String\n}\n\n"
                            "model List {\n  id String @id\n  name String\n}\n",
    "web/package.json": '{"dependencies": {"react": "^19", "react-router-dom": "^7"}}',
    "web/src/main.tsx": "import { createBrowserRouter } from 'react-router-dom';\n"
                        "const router = createBrowserRouter([{ path: '/', element: <Home /> }, { path: '/tasks/:id', element: <Task /> }]);\n",
    "web/src/index.css": ":root {\n  --primary: #2563eb;\n  --background: #ffffff;\n  --foreground: #111827;\n}\n",
    "server/tests/tasks.test.ts": "test('creates a task', () => {});\n",
    ".env": "DATABASE_URL=postgres://secret\n",
    "deploy/key.pem": "-----BEGIN PRIVATE KEY-----\nabc\n",
    "web/public/logo.png": b"\x89PNG\r\n\x1a\n\x00\x00\x00binary",
}


def tarball(files: dict[str, str | bytes], top: str = f"acme-todo-{SHA[:7]}", extra=None) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for path, content in files.items():
            data = content.encode() if isinstance(content, str) else content
            info = tarfile.TarInfo(f"{top}/{path}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        if extra:
            extra(tar)
    return buf.getvalue()


class FakeSource:
    """GitHub for tests: acme/todo with branches main and dev."""

    def __init__(self, files: dict[str, str | bytes] | None = None, fail_download: SourceError | None = None, slow: float = 0):
        self.files = TODO_APP if files is None else files
        self.fail_download = fail_download
        self.slow = slow
        self.callers: list = []
        self.others: dict[str, tuple[RepoInfo, dict[str, str | bytes]]] = {}  # more repos: full name → (info, files)

    async def repos(self, caller, query: str = ""):
        self.callers.append(caller)
        found = [RepoInfo("acme/todo", 1, True, "main", "The to-do app", None), RepoInfo("acme/site", 2, False, "main", "", None),
                 *[info for info, _ in self.others.values()]]
        return [r for r in found if query.lower() in r.full_name]

    async def repo(self, caller, ref: RepoRef):
        self.callers.append(caller)
        if ref.full_name.lower() in self.others:
            return self.others[ref.full_name.lower()][0]
        if ref.full_name.lower() != "acme/todo":
            raise SourceError("repo_not_found", f"GitHub says {ref.full_name} doesn't exist.", 404)
        return RepoInfo("acme/todo", 1, True, "main", "The to-do app", None)

    async def branches(self, caller, ref: RepoRef, query: str = ""):
        return [b for b in ("dev", "main") if query in b]

    async def commit(self, caller, ref: RepoRef, branch: str):
        if branch not in ("main", "dev"):
            raise SourceError("branch_not_found", f"{ref.full_name} has no branch called {branch}.", 404)
        return SHA

    async def download(self, caller, ref: RepoRef, sha: str, target: Path, max_bytes: int) -> int:
        if self.slow:
            import asyncio

            await asyncio.sleep(self.slow)
        if self.fail_download:
            raise self.fail_download
        data = tarball(self.others[ref.full_name.lower()][1] if ref.full_name.lower() in self.others else self.files)
        target.write_bytes(data)
        return len(data)


PROFILE_ARGS = {
    "name": "Todo",
    "summary": "Todo is a to-do list app for small teams.\n\nIt is built with Express, Prisma and React.",
    "domain": {"label": "task management", "confidence": "high", "why": "README and the Task model"},
    "audience": "Small teams",
    "features": [{"title": "Tasks", "summary": "Create tasks with due dates"}],
    "endpoints": [
        {"method": "GET", "path": "/api/tasks", "summary": "List tasks", "file": "server/src/routes/tasks.ts"},
        {"method": "POST", "path": "/api/tasks", "summary": "Create a task", "change": True, "inputs": "title, dueAt",
         "file": "server/src/routes/tasks.ts"},
        {"method": "DELETE", "path": "/api/tasks/:id", "summary": "Delete a task", "change": True, "blocked": True,
         "file": "server/src/routes/tasks.ts"},
        {"method": "POST", "path": "/api/auth/login", "summary": "Sign in", "change": True, "blocked": True},
    ],
    "entities": [{"name": "Task", "summary": "A to-do item"}],
    "pages": [{"route": "/tasks/:id", "summary": "One task"}],
    "agent_md": "You help people with their to-do lists.",
    "skills": [{"name": "Tasks", "title": "Tasks", "description": "List and add tasks", "endpoints": ["GET /api/tasks", "POST /api/tasks"],
                "body": "Tasks have a title and a due date."}],
    "blocked_paths": ["^/api/auth(/|$)", "DELETE ^/api/tasks/[^/]+$", "([bad"],
    "prompt_ideas": ["Where are tasks created?", "Explain how due dates work"],
}


def profile_reply():
    return ai(call("write_profile", PROFILE_ARGS, "p1"))
