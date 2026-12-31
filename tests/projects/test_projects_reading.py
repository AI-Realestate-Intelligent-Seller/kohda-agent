"""Onboarding's plain-code parts: repo links, the safe unpacker, the map, the extractors, the index and the chat tools."""

from __future__ import annotations

import asyncio
import io
import tarfile

import httpx
import pytest
from projects_support import TODO_APP, tarball

from kohda.projects import archive, extractors, github_source, indexer, mapper
from kohda.projects import tools as project_tools
from kohda.projects.github_source import SourceError, parse_repo, valid_branch
from kohda.projects.repository import MemoryProjectRepo, tsquery

LIMITS = archive.Limits(max_entries=1000, max_total_bytes=10 << 20, max_file_bytes=1 << 20)


@pytest.mark.parametrize(("text", "full", "branch"), [
    ("acme/todo", "acme/todo", None),
    ("https://github.com/acme/todo", "acme/todo", None),
    ("github.com/acme/todo.git", "acme/todo", None),
    ("https://github.com/acme/todo/tree/feature/due-dates", "acme/todo", "feature/due-dates"),
    ("git@github.com:acme/todo.git", "acme/todo", None),
    ("https://www.github.com/acme/todo/?tab=readme", "acme/todo", None),
])
def test_repo_links(text, full, branch):
    ref = parse_repo(text)
    assert ref.full_name == full and ref.branch == branch


@pytest.mark.parametrize("bad", ["", "todo", "https://gitlab.com/acme/todo", "acme/../x", "a/b/c", "acme/to do"])
def test_bad_repo_links(bad):
    with pytest.raises(SourceError):
        parse_repo(bad)


def test_branch_names():
    assert valid_branch("main") and valid_branch("feature/due-dates") and valid_branch("release-1.2")
    for bad in ("", "a..b", "a b", "-x", "x.lock", "a~1", "a:b", "/x", "x/"):
        assert not valid_branch(bad), bad


def _unpack(tmp_path, data: bytes, limits=LIMITS) -> archive.Unpacked:
    src = tmp_path / "a.tar.gz"
    src.write_bytes(data)
    dest = tmp_path / "out"
    dest.mkdir()
    return archive.unpack(src, dest, limits)


def test_unpack_keeps_text_and_skips_secrets_and_binaries(tmp_path):
    out = _unpack(tmp_path, tarball(TODO_APP))
    root = tmp_path / "out"
    assert (root / "README.md").read_text().startswith("# Todo")
    assert not (root / ".env").exists() and not (root / "deploy/key.pem").exists()  # secrets never written
    assert not (root / "web/public/logo.png").exists()  # binary
    assert out.skipped_secret == 2 and out.skipped_binary == 1
    assert out.kept == len(TODO_APP) - 3


def test_unpack_refuses_hostile_entries(tmp_path):
    def evil(tar: tarfile.TarFile) -> None:
        for name in ("../../escape.txt", "/abs.txt", "top/../../up.txt"):
            info = tarfile.TarInfo(name)
            info.size = 2
            tar.addfile(info, io.BytesIO(b"hi"))
        link = tarfile.TarInfo("top/link")
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
        tar.addfile(link)
        hard = tarfile.TarInfo("top/hard")
        hard.type, hard.linkname = tarfile.LNKTYPE, "top/README.md"
        tar.addfile(hard)

    out = _unpack(tmp_path, tarball({"README.md": "hi"}, top="top", extra=evil))
    assert out.kept == 1
    assert sorted(p.name for p in (tmp_path / "out").rglob("*")) == ["README.md"]
    assert not (tmp_path / "escape.txt").exists() and not (tmp_path.parent / "escape.txt").exists()


def test_unpack_limits(tmp_path):
    many = {f"f{i}.txt": "x" for i in range(20)}
    with pytest.raises(archive.ArchiveError) as e:
        _unpack(tmp_path, tarball(many), archive.Limits(max_entries=5, max_total_bytes=1 << 20, max_file_bytes=1 << 20))
    assert e.value.code == "repo_too_large"
    (tmp_path / "again").mkdir()
    out = _unpack(tmp_path / "again", tarball({"big.txt": "x" * 5000, "ok.txt": "y"}),
                  archive.Limits(max_entries=50, max_total_bytes=1 << 20, max_file_bytes=1000))
    assert out.skipped_large == 1 and out.kept == 1
    (tmp_path / "total").mkdir()
    with pytest.raises(archive.ArchiveError):
        _unpack(tmp_path / "total", tarball({"a.txt": "x" * 600, "b.txt": "y" * 600}),
                archive.Limits(max_entries=50, max_total_bytes=1000, max_file_bytes=1000))


def test_unpack_without_limits(tmp_path):
    out = _unpack(tmp_path, tarball({f"f{i}.txt": "x" * 600 for i in range(20)}),
                  archive.Limits(max_entries=0, max_total_bytes=0, max_file_bytes=1000))
    assert out.kept == 20


def test_download_without_a_limit(tmp_path, monkeypatch):
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.host == "files.test":
            return httpx.Response(200, content=b"x" * 5000)
        return httpx.Response(302, headers={"location": "https://files.test/repo.tar.gz"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    monkeypatch.setattr(github_source.connector_http, "http", lambda: client)
    source = github_source.GithubSource()

    async def get(caller, path, **kw):
        return await client.get("https://api.test" + path)

    monkeypatch.setattr(source, "_get", get)
    ref, target = github_source.RepoRef("o", "r"), tmp_path / "a.tar.gz"
    assert asyncio.run(source.download(None, ref, "a" * 40, target, 0)) == 5000
    with pytest.raises(github_source.SourceError) as e:
        asyncio.run(source.download(None, ref, "a" * 40, target, 1000))
    assert e.value.code == "repo_too_large"


def test_unpack_bad_archive(tmp_path):
    with pytest.raises(archive.ArchiveError) as e:
        _unpack(tmp_path, b"not a tarball")
    assert e.value.code == "bad_archive"


@pytest.fixture
def todo(tmp_path):
    src = tmp_path / "a.tar.gz"
    src.write_bytes(tarball(TODO_APP))
    dest = tmp_path / "repo"
    dest.mkdir()
    archive.unpack(src, dest, LIMITS)
    return mapper.map_repo(dest)


def test_map(todo):
    assert {"Express", "Prisma", "React", "React Router"} <= set(todo.frameworks)
    assert todo.languages[0]["name"] == "TypeScript"
    assert set(todo.manifests) == {"package.json", "server/package.json", "web/package.json"}
    assert "web" in todo.frontend_roots and "server/src/app.ts" in todo.entry_points
    assert "README.md" in todo.docs
    assert "Languages: TypeScript" in todo.describe()


def test_extractors_on_the_todo_app(todo):
    found = extractors.run_all(todo)
    assert {e.key for e in found.endpoints} == {"GET /", "POST /", "DELETE /:id"}  # as written; the mount is fixed later
    assert all(e.file == "server/src/routes/tasks.ts" and e.line and e.source == "found" for e in found.endpoints)
    assert [e.change for e in found.endpoints] == [False, True, True]
    assert {e.name: e.fields for e in found.entities} == {"Task": ["id", "title", "dueAt", "listId"], "List": ["id", "name"]}
    assert {p.route for p in found.pages} == {"/", "/tasks/:id"}
    assert "server/tests/tasks.test.ts" not in found.files  # tests aren't scanned


@pytest.mark.parametrize(("path", "text", "keys"), [
    ("api/main.py", ("from fastapi import APIRouter\nrouter = APIRouter(prefix='/lists')\n@router.get('/{id}')\ndef one(): ...\n"
                     "@router.post('')\ndef add(): ...\n"), {"GET /lists/{id}", "POST /lists"}),
    ("app.py", "from flask import Flask\napp = Flask(__name__)\n@app.route('/tasks', methods=['GET', 'POST'])\ndef tasks(): ...\n",
     {"GET /tasks", "POST /tasks"}),
    ("todo/urls.py", "urlpatterns = [path('tasks/<int:pk>/', views.task), path('', include('x.urls'))]",
     {"ANY /tasks/:pk/"}),
    ("app/api/tasks/[id]/route.ts", "export async function GET() {}\nexport const PATCH = () => {}\n",
     {"GET /api/tasks/:id", "PATCH /api/tasks/:id"}),
    ("src/tasks.controller.ts", "@Controller('tasks')\nexport class C {\n  @Get(':id') one() {}\n  @Post() add() {}\n}",
     {"GET /tasks/:id", "POST /tasks"}),
    ("config/routes.rb", "Rails.application.routes.draw do\n  resources :tasks, only: [:index, :create]\n  get '/health', to: 'h#show'\nend",
     {"GET /tasks", "POST /tasks", "GET /health"}),
    ("main.go", 'r.GET("/tasks", list)\nhttp.HandleFunc("POST /lists", add)\n', {"GET /tasks", "POST /lists"}),
    ("routes/api.php", "Route::get('/tasks', [T::class, 'index']);\nRoute::delete('tasks/{id}', [T::class, 'destroy']);",
     {"GET /tasks", "DELETE /tasks/{id}"}),
    ("openapi.yaml", ("openapi: 3.0.0\nservers: [{url: 'https://x.test/v1'}]\npaths:\n  /tasks:\n    get: {summary: List}\n"
                      "    post: {requestBody: {}}\n"), {"GET /v1/tasks", "POST /v1/tasks"}),
])
def test_endpoint_extractors(tmp_path, path, text, keys):
    (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / path).write_text(text)
    found = extractors.run_all(mapper.map_repo(tmp_path))
    assert {e.key for e in found.endpoints} == keys


def test_entity_and_page_extractors(tmp_path):
    files = {
        "db/001.sql": "create table if not exists lists (\n  id text primary key,\n  name text not null,\n  constraint x unique (name)\n);",
        "models.py": "from django.db import models\nclass Task(models.Model):\n    title = models.CharField()\n    due = models.DateField()\n",
        "schema.ts": "import { pgTable, text } from 'drizzle-orm/pg-core';\nexport const tags = pgTable('tags', {\n  id: text('id'),\n  label: text('label'),\n});",
        "app/(main)/lists/[id]/page.tsx": "export default function Page() {}",
        "pages/about.vue": "<template></template>",
    }
    for path, text in files.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(text)
    found = extractors.run_all(mapper.map_repo(tmp_path))
    assert {e.name: e.fields for e in found.entities} == {"lists": ["id", "name"], "Task": ["title", "due"], "tags": ["id", "label"]}
    assert {p.route for p in found.pages} == {"/lists/:id", "/about"}


def test_index_and_words(todo):
    words = indexer.split_words("createTask due_at HTTPServer plain")
    assert {"create task", "due at", "http server"} <= set(words.split("  ")) or all(w in words for w in ("create task", "due at", "http server"))
    assert "plain" not in words  # one-word names add nothing
    kept = indexer.build(todo, 10 << 20)
    config = next(f for f in kept.files if f.path == "server/src/config.ts")
    assert "sk-ant" not in config.content and kept.redacted_lines == 1  # credential-looking lines never stored
    pieces = [c for c in kept.chunks if c.path == "server/src/routes/tasks.ts"]
    assert pieces and "create task" in pieces[0].terms
    small = indexer.build(todo, 300)  # the storage limit: tests and config go first
    assert small.left_out and "README.md" in {f.path for f in small.files}


def test_long_files_are_cut_into_overlapping_pieces():
    text = "\n".join(f"line {i}" for i in range(1, 201))
    pieces = indexer.chunk_file("notes.txt", text, "config")
    assert [(c.start_line, c.end_line) for c in pieces] == [(1, 80), (71, 150), (141, 200)]


def test_tsquery_is_safe():
    assert tsquery(["create", "task", "x'); drop table", "a"]) == "create:* | task:* | xdroptable:* | a"
    assert tsquery(["!!", ""]) == ""


async def test_project_tools(todo):
    repo = MemoryProjectRepo()
    kept = indexer.build(todo, 10 << 20)
    await repo.replace_files("prj_1", kept.files, kept.chunks)
    found = await project_tools.search(repo, "prj_1", "where is createTask?")
    assert "server/src/routes/tasks.ts" in found and "createTask" in found
    assert "Nothing in this project matches" in await project_tools.search(repo, "prj_1", "zebra")
    assert "Give some words" in await project_tools.search(repo, "prj_1", "?? the")
    top = await project_tools.list_folder(repo, "prj_1", "")
    assert "server/" in top and "README.md" in top and ".env" not in top
    assert "routes/" in await project_tools.list_folder(repo, "prj_1", "server/src")
    assert "inside the project" in await project_tools.list_folder(repo, "prj_1", "../etc")
    assert "No folder" in await project_tools.list_folder(repo, "prj_1", "nowhere")
    page = await project_tools.read(repo, "prj_1", "server/src/routes/tasks.ts", 1)
    assert "    4  router.get('/', listTasks);" in page
    assert "No file '.env'" in await project_tools.read(repo, "prj_1", ".env", 1)
    assert "has only" in await project_tools.read(repo, "prj_1", "README.md", 999)
    assert (await project_tools.run_tool(repo, "prj_1", "project_read", {"path": "README.md", "start_line": "x"}))[1] is True
    assert await project_tools.search(repo, "prj_other", "createTask") != found  # another project sees nothing
