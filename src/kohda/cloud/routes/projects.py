"""Projects (Phase 3): onboarding a GitHub repo into a workspace.

Pickers (the person's own GitHub connection):
  GET  /workspaces/{id}/github/repos?q=                          their repositories
  GET  /workspaces/{id}/github/repos/{owner}/{repo}/branches?q=   a repository's branches (and its default)
Projects (everyone in the workspace reads; owners and admins change):
  GET    /workspaces/{id}/projects                   · POST /workspaces/{id}/projects {repo, branch?, others?}
  GET    /workspaces/{id}/projects/{pid}             · DELETE /workspaces/{id}/projects/{pid}
  POST   /workspaces/{id}/projects/{pid}/runs {branch?}   run onboarding again
  GET    /workspaces/{id}/projects/{pid}/runs/{rid}  · POST …/runs/{rid}/cancel
  GET    /workspaces/{id}/projects/{pid}/profile     the newest profile, the approved one, and what changed
  PATCH  /workspaces/{id}/projects/{pid}/profiles/{prid}           the owner's edits
  POST   /workspaces/{id}/projects/{pid}/profiles/{prid}/approve   "Looks right"
More repos in one project (a frontend and its backend):
  GET    /workspaces/{id}/projects/{pid}/linked/suggestions       the person's repos that look like the rest of the app
  POST   /workspaces/{id}/projects/{pid}/linked {repo, branch?}   add one (onboarding runs again, reading all of them)
  DELETE /workspaces/{id}/projects/{pid}/linked/{owner}/{name}    take one out
  POST   /workspaces/{id}/projects/{pid}/main {repo}              make one of them the main repo (nothing is read again)
Adding or taking out a repo while onboarding runs starts it again with the new set."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter
from pydantic import BaseModel, Field, StringConstraints

from kohda.api.tracing import TracedRoute
from kohda.cloud.models import User, Workspace
from kohda.cloud.security import Me, Repo, member_of
from kohda.core.caller import Caller
from kohda.core.errors import KohdaError
from kohda.panel import service as panels
from kohda.projects import app_pack, service
from kohda.projects.github_source import (
    GithubSource,
    RepoInfo,
    RepoRef,
    SourceError,
    parse_repo,
    valid_branch,
)
from kohda.projects.linking import MAX_LINKED
from kohda.projects.models import Edits, Project, SkillFile, StoredProfile
from kohda.projects.profile import together
from kohda.projects.repository import DuplicateProject, ProjectRepo

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["Projects"], route_class=TracedRoute)
MAX_PROJECTS = 50  # per workspace, for now


def _projects() -> ProjectRepo:
    found = service.repo()
    if not found:
        raise KohdaError(501, "not_available", "Projects aren't available on this Kohda.")
    return found


def _source() -> GithubSource:
    return service.runner().source if service.runner() else GithubSource()


def _caller(ws: Workspace, me: User) -> Caller:
    return Caller(id=f"{ws.id}:{me.id}", name=me.name, email=me.email, role=ws.role, headers={}, channel="web")


def _manager(ws: Workspace) -> None:
    if ws.role not in ("owner", "admin"):
        raise KohdaError(403, "forbidden", "Only the workspace's owner or admins can onboard and review projects.")


def _source_error(e: SourceError) -> KohdaError:
    return KohdaError(e.status, e.code, e.message)


async def _project(workspace_id: str, project_id: str, me: User, r: Repo) -> tuple[Workspace, Project]:
    ws = await member_of(workspace_id, me, r)
    project = await _projects().project(ws.id, project_id)
    if not project or service.is_self(project):
        raise KohdaError(404, "not_found", "No such project.")
    return ws, project


def _has_repo(project: Project) -> None:
    if project.kind == "app":
        raise KohdaError(409, "no_repo", "This app isn't connected through a repository: it sends Kohda its own description.")


async def _view(project: Project) -> dict:
    repo = _projects()
    latest = (await repo.latest_runs([project.id])).get(project.id)
    use_id = project.approved_profile_id or project.latest_profile_id
    sp = await repo.profile(project.id, use_id) if use_id else None
    return service.project_json(project, latest, sp)


# ---------------------------------------------------------------- pickers


@router.get("/github/repos", summary="The person's GitHub repositories (for the picker)")
async def github_repos(workspace_id: str, me: Me, r: Repo, q: str = ""):
    ws = await member_of(workspace_id, me, r)
    try:
        found = await _source().repos(_caller(ws, me), q[:100])
    except SourceError as e:
        raise _source_error(e) from e
    return [{"fullName": x.full_name, "private": x.private, "defaultBranch": x.default_branch,
             "description": x.description[:200], "pushedAt": x.pushed_at} for x in found[:300]]


@router.get("/github/repos/{owner}/{name}/branches", summary="A repository's branches (for the picker)")
async def github_branches(workspace_id: str, owner: str, name: str, me: Me, r: Repo, q: str = ""):
    ws = await member_of(workspace_id, me, r)
    try:
        ref = parse_repo(f"{owner}/{name}")
        info = await _source().repo(_caller(ws, me), ref)
        names = await _source().branches(_caller(ws, me), ref, q[:100])
    except SourceError as e:
        raise _source_error(e) from e
    names = sorted(names, key=lambda b: (b != info.default_branch, b.lower()))
    return {"defaultBranch": info.default_branch, "branches": names[:300]}


# ---------------------------------------------------------------- projects


class RepoPick(BaseModel):
    repo: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)]
    branch: Annotated[str, StringConstraints(strip_whitespace=True, max_length=250)] | None = None


class NewProject(RepoPick):
    others: list[RepoPick] = Field(default_factory=list, max_length=MAX_LINKED)  # the app's other repos, read with it
    openToUsers: bool = False  # "Allow other users to use Kohda in this project" (panel/access.py)


async def _pick(caller: Caller, pick: RepoPick) -> tuple[RepoInfo, str]:
    """A repo the person can read, and the branch to use (its default unless they chose one). Raises KohdaError."""
    try:
        ref = parse_repo(pick.repo)
        info = await _source().repo(caller, ref)
        branch = pick.branch or ref.branch or info.default_branch
        if not valid_branch(branch):
            raise SourceError("bad_branch", "That isn't a valid branch name.")
        await _source().commit(caller, RepoRef(*info.full_name.split("/", 1)), branch)  # the branch exists
    except SourceError as e:
        raise _source_error(e) from e
    return info, branch


def _linked(info: RepoInfo, branch: str) -> dict:
    return {"repo": info.full_name, "branch": branch, "private": info.private}


class RerunBody(BaseModel):
    branch: Annotated[str, StringConstraints(strip_whitespace=True, max_length=250)] | None = None  # another one: change to it
    repo: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] | None = None  # whose branch; the main repo by default


@router.get("/projects", summary="The workspace's projects")
async def list_projects(workspace_id: str, me: Me, r: Repo):
    ws = await member_of(workspace_id, me, r)
    repo = _projects()
    rows = [p for p in await repo.projects(ws.id) if not service.is_self(p)]
    latest = await repo.latest_runs([p.id for p in rows])
    out = []
    for p in rows:
        use_id = p.approved_profile_id or p.latest_profile_id
        sp = await repo.profile(p.id, use_id) if use_id else None
        out.append(service.project_json(p, latest.get(p.id), sp))
    return out


@router.post("/projects", status_code=201, summary="Onboard a repository (owner or admin)")
async def create_project(workspace_id: str, body: NewProject, me: Me, r: Repo):
    ws = await member_of(workspace_id, me, r)
    _manager(ws)
    repo = _projects()
    if len(await repo.projects(ws.id)) >= MAX_PROJECTS:
        raise KohdaError(409, "too_many", f"A workspace can have up to {MAX_PROJECTS} projects.")
    caller = _caller(ws, me)
    (info, branch), *others = await together(*(_pick(caller, x) for x in (body, *body.others)))
    linked = {i.full_name.lower(): _linked(i, b) for i, b in others if i.full_name.lower() != info.full_name.lower()}
    try:
        project = await repo.create_project(ws.id, me.id, info.full_name.split("/", 1)[1], info.full_name, info.id, info.private, branch)
    except DuplicateProject as e:
        raise KohdaError(409, "already_onboarded", f"{info.full_name} ({branch}) is already a project here.",
                         {"projectId": e.project_id}) from e
    if linked:
        await repo.set_linked(project.id, list(linked.values()))
        project = await repo.project(ws.id, project.id) or project
    if body.openToUsers:
        panel = await panels.repo().create(project.id)
        panel.open_to_users = True
        await panels.repo().save(panel)
    run = await repo.add_run(project.id, me.id, branch)
    service.runner().start(project, run, me, ws.role)
    return await _view(await repo.project(ws.id, project.id) or project)


@router.get("/projects/{project_id}", summary="One project, with its newest run")
async def read_project(workspace_id: str, project_id: str, me: Me, r: Repo):
    _, project = await _project(workspace_id, project_id, me, r)
    view = await _view(project)
    view["runs"] = [service.run_json(x) for x in await _projects().runs(project.id, 10)]
    return view


@router.delete("/projects/{project_id}", status_code=204, summary="Delete a project and everything Kohda kept of it (owner or admin)")
async def delete_project(workspace_id: str, project_id: str, me: Me, r: Repo):
    ws, project = await _project(workspace_id, project_id, me, r)
    _manager(ws)
    from kohda.projects import removal

    await removal.delete(project)


@router.get("/projects/{project_id}/removal", summary="Is the chatbot in the project's code, and is a task taking it out?")
async def read_removal(workspace_id: str, project_id: str, me: Me, r: Repo):
    from kohda.projects import removal

    _, project = await _project(workspace_id, project_id, me, r)
    return await removal.view(project)


@router.post("/projects/{project_id}/removal", status_code=201,
             summary="Take the chatbot out of the code, then delete the project: a coding task, and approving it deletes the project")
async def start_removal(workspace_id: str, project_id: str, me: Me, r: Repo):
    from kohda.coding import service as desk
    from kohda.projects import removal

    ws, project = await _project(workspace_id, project_id, me, r)
    _manager(ws)
    _has_repo(project)
    return await removal.start(project, desk.caller_for(ws.id, me.id, ws.role), me.id)


@router.post("/projects/{project_id}/runs", status_code=201, summary="Run onboarding again, or change a repo to another branch (owner or admin)")
async def rerun(workspace_id: str, project_id: str, body: RerunBody, me: Me, r: Repo):
    ws, project = await _project(workspace_id, project_id, me, r)
    _manager(ws)
    _has_repo(project)
    repo = _projects()
    latest = (await repo.latest_runs([project.id])).get(project.id)
    if latest and latest.active:
        raise KohdaError(409, "run_in_progress", "Onboarding is already running for this project.")
    full, current = next(((x, b) for x, b in project.repos if x.lower() == (body.repo or project.repo_full_name).lower()), ("", ""))
    if not full:
        raise KohdaError(404, "not_linked", "That repo isn't part of this project.")
    branch, main = body.branch or current, full == project.repo_full_name
    caller = _caller(ws, me)
    try:
        if not valid_branch(branch):
            raise SourceError("bad_branch", "That isn't a valid branch name.")
        await _source().commit(caller, RepoRef(*full.split("/", 1)), branch)
    except SourceError as e:
        raise _source_error(e) from e
    switch = None
    if branch != current:
        if main and await repo.find_project(ws.id, full, branch):
            raise KohdaError(409, "already_onboarded", f"{full} ({branch}) is already a project here.")
        # The project moves when the new branch has been read (projects/runner.py): until then, and if that fails, nothing
        # changes. "use": the owner approved this project before, so its chatbot goes along without another review.
        switch = {"repo": full, "from": current, "to": branch, "use": bool(project.approved_profile_id)}
    return await _start(ws, me, project, switch)


async def _start(ws: Workspace, me: User, project: Project, switch: dict | None = None) -> dict:
    main = switch and switch["repo"] == project.repo_full_name
    run = await _projects().add_run(project.id, me.id, switch["to"] if switch and main else project.branch)
    if switch:
        run.stats = {"switch": switch}
        await _projects().save_run(run)
    service.runner().start(project, run, me, ws.role)
    return service.run_json(run)


@router.get("/projects/{project_id}/runs/{run_id}", summary="One run, with its steps (poll while it runs)")
async def read_run(workspace_id: str, project_id: str, run_id: str, me: Me, r: Repo):
    _, project = await _project(workspace_id, project_id, me, r)
    run = await _projects().run(project.id, run_id)
    if not run:
        raise KohdaError(404, "not_found", "No such run.")
    return service.run_json(run)


@router.post("/projects/{project_id}/runs/{run_id}/cancel", summary="Stop a run (owner or admin)")
async def cancel_run(workspace_id: str, project_id: str, run_id: str, me: Me, r: Repo):
    ws, project = await _project(workspace_id, project_id, me, r)
    _manager(ws)
    run = await _projects().run(project.id, run_id)
    if not run:
        raise KohdaError(404, "not_found", "No such run.")
    if not run.active:
        raise KohdaError(409, "not_running", "That run has already finished.")
    return service.run_json(await service.runner().cancel(run))


# ---------------------------------------------------------------- the profile and its review


@router.get("/projects/{project_id}/profile", summary="The newest profile, the approved one, and what changed between them")
async def read_profile(workspace_id: str, project_id: str, me: Me, r: Repo):
    _, project = await _project(workspace_id, project_id, me, r)
    repo = _projects()
    latest = await repo.profile(project.id, project.latest_profile_id) if project.latest_profile_id else None
    approved = await repo.profile(project.id, project.approved_profile_id) if project.approved_profile_id else None
    if not latest:
        raise KohdaError(404, "no_profile", "Onboarding hasn't written a profile yet.")
    return {"latest": service.profile_json(latest), "approved": service.profile_json(approved) if approved else None,
            "changes": None if approved and approved.id == latest.id else service.diff(approved.profile if approved else None, latest.profile),
            # an app's own files: what Kohda could do with the new ones that it couldn't before
            "access": app_pack.widened(approved.profile, latest.profile) if project.kind == "app" and approved and approved.id != latest.id else []}


class SkillBody(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[a-z0-9-]{1,60}$")]
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    description: Annotated[str, StringConstraints(max_length=300)] = ""
    endpoints: list[Annotated[str, StringConstraints(max_length=300)]] = Field(default_factory=list, max_length=60)
    body: Annotated[str, StringConstraints(max_length=20_000)] = ""


class EditsBody(BaseModel):
    summary: Annotated[str, StringConstraints(max_length=8000)] | None = None
    domain: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] | None = None
    promptIdeas: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=140)]] | None = Field(default=None, max_length=6)
    skills: list[SkillBody] | None = Field(default=None, max_length=40)
    endpointSwitches: dict[str, bool] | None = None
    website: bool | None = None  # "This is a public website" / "This isn't"
    allowDeletes: bool | None = None  # deletes allowed, and blocked endpoints may be switched on


def switched(sp: StoredProfile, changes: dict[str, bool] | None, allow_deletes: bool | None) -> tuple[dict[str, bool], bool]:
    """The profile's action switches with these changes made, and whether deletes are allowed."""
    known = {e.key: e for e in sp.profile.endpoints}
    switches = dict(sp.edits.endpoint_switches)
    allow = sp.edits.allow_deletes if allow_deletes is None else allow_deletes
    for key, on in (changes or {}).items():
        if key not in known:
            raise KohdaError(400, "bad_request", f"No endpoint {key} in this profile.")
        if on and known[key].blocked and not allow:
            raise KohdaError(400, "blocked", f"{key} is blocked: allow deletes and blocked actions first.")
        switches[key] = on
    return switches, allow


async def approve_latest(repo: ProjectRepo, project: Project, profile_id: str, by: str | None) -> None:
    if profile_id != project.latest_profile_id:
        raise KohdaError(409, "not_latest", "A newer profile exists: review that one.")
    latest = (await repo.latest_runs([project.id])).get(project.id)
    if latest and latest.active:
        raise KohdaError(409, "run_in_progress", "Onboarding is running again: wait for it to finish, then review.")
    await repo.approve(project.id, profile_id, by)
    if project.kind == "app":
        from kohda.agent_folder.skills import agent_from
        from kohda.panel import service as panels

        sp, panel = await repo.profile(project.id, profile_id), await panels.repo().panel(project.id)
        if sp and panel:
            panel.api_base = agent_from(sp.profile.agent_md).api_prefix
            await panels.repo().save(panel)


@router.patch("/projects/{project_id}/profiles/{profile_id}", summary="Change what onboarding wrote (owner or admin)")
async def edit_profile(workspace_id: str, project_id: str, profile_id: str, body: EditsBody, me: Me, r: Repo):
    ws, project = await _project(workspace_id, project_id, me, r)
    _manager(ws)
    repo = _projects()
    sp = await repo.profile(project.id, profile_id)
    if not sp:
        raise KohdaError(404, "not_found", "No such profile.")
    if project.kind == "app" and body.skills is not None:
        raise KohdaError(409, "app_owns_skills", "The skills come from the app itself. Change them there, and it sends them again.")
    switches, allow = switched(sp, body.endpointSwitches, body.allowDeletes)
    edits = Edits(
        summary=body.summary if body.summary is not None else sp.edits.summary,
        domain=body.domain if body.domain is not None else sp.edits.domain,
        prompt_ideas=body.promptIdeas if body.promptIdeas is not None else sp.edits.prompt_ideas,
        skills=[SkillFile(**s.model_dump()) for s in body.skills] if body.skills is not None else sp.edits.skills,
        website=body.website if body.website is not None else sp.edits.website,
        endpoint_switches=switches,
        allow_deletes=allow,
    )
    await repo.save_edits(project.id, sp.id, edits, me.id)
    if body.website and project.latest_profile_id == sp.id:  # a website has nothing to review first (projects/runner.py)
        await repo.approve(project.id, sp.id, me.id)
    fresh = await repo.profile(project.id, sp.id)
    assert fresh
    return service.profile_json(fresh)


@router.post("/projects/{project_id}/profiles/{profile_id}/approve", summary="Looks right: use this profile (owner or admin)")
async def approve_profile(workspace_id: str, project_id: str, profile_id: str, me: Me, r: Repo):
    ws, project = await _project(workspace_id, project_id, me, r)
    _manager(ws)
    repo = _projects()
    await approve_latest(repo, project, profile_id, me.id)
    return await _view(await repo.project(ws.id, project.id) or project)


# ---------------------------------------------------------------- more repos in one project


@router.get("/projects/{project_id}/linked/suggestions", summary="Repos that look like the rest of this app (its backend)")
async def linked_suggestions(workspace_id: str, project_id: str, me: Me, r: Repo):
    from kohda.projects import linking

    ws, project = await _project(workspace_id, project_id, me, r)
    _has_repo(project)
    hosts = await linking.api_hosts(_projects(), project)
    try:
        repos = await _source().repos(_caller(ws, me))
    except SourceError as e:
        raise _source_error(e) from e
    found = linking.rank(project, repos, hosts, {x.full_name: x.homepage for x in repos})
    return {"apiHosts": hosts, "suggestions": [x.as_json() for x in found]}


async def _rerun_all(ws: Workspace, me: User, project: Project) -> dict:
    """Onboarding with the repos the project has now. One still running reads the old set: it stops first."""
    latest = (await _projects().latest_runs([project.id])).get(project.id)
    switch = None
    if latest and latest.active:
        switch = latest.stats.get("switch")  # a change of branch on its way goes on
        await service.runner().cancel(latest)
    return await _start(ws, me, project, switch if switch and switch["repo"] in {x for x, _ in project.repos} else None)


@router.post("/projects/{project_id}/linked", status_code=201, summary="Add another repo to the project (owner or admin)")
async def link_repo(workspace_id: str, project_id: str, body: RepoPick, me: Me, r: Repo):
    ws, project = await _project(workspace_id, project_id, me, r)
    _manager(ws)
    _has_repo(project)
    info, branch = await _pick(_caller(ws, me), body)
    if info.full_name.lower() in {x.lower() for x, _ in project.repos}:
        raise KohdaError(409, "already_linked", f"{info.full_name} is already part of this project.")
    if len(project.linked) >= MAX_LINKED:
        raise KohdaError(409, "too_many", f"A project can have up to {MAX_LINKED} more repos.")
    await _projects().set_linked(project.id, [*project.linked, _linked(info, branch)])
    project = await _projects().project(ws.id, project.id) or project
    run = await _rerun_all(ws, me, project)
    return {**await _view(project), "run": run}


@router.delete("/projects/{project_id}/linked/{owner}/{name}", summary="Take a repo out of the project (owner or admin)")
async def unlink_repo(workspace_id: str, project_id: str, owner: str, name: str, me: Me, r: Repo):
    ws, project = await _project(workspace_id, project_id, me, r)
    _manager(ws)
    full = f"{owner}/{name}".lower()
    if full not in {x["repo"].lower() for x in project.linked}:
        raise KohdaError(404, "not_linked", "That repo isn't part of this project.")
    await _projects().set_linked(project.id, [x for x in project.linked if x["repo"].lower() != full])
    project = await _projects().project(ws.id, project.id) or project
    run = await _rerun_all(ws, me, project)
    return {**await _view(project), "run": run}


class MainBody(BaseModel):
    repo: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)]


@router.post("/projects/{project_id}/main", summary="Make one of the project's repos the main one (owner or admin)")
async def set_main(workspace_id: str, project_id: str, body: MainBody, me: Me, r: Repo):
    """The main repo is where coding tasks start, and whose preview they show. Onboarding reads all the repos the same
    way, each in its own folder, so nothing is read again, and it can change while onboarding runs."""
    from kohda.coding import service as desk
    from kohda.coding.models import OPEN

    ws, project = await _project(workspace_id, project_id, me, r)
    _manager(ws)
    _has_repo(project)
    chosen = next((x for x in project.linked if x["repo"].lower() == body.repo.lower()), None)
    if not chosen:
        if body.repo.lower() == project.repo_full_name.lower():
            return await _view(project)
        raise KohdaError(404, "not_linked", "That repo isn't part of this project.")
    if task := next((t for t in await desk.repo().list(project.id) if t.status in OPEN), None):
        raise KohdaError(409, "task_open", f"Coding task #{task.number} is still open and works on the main repo. Finish or cancel it first.")
    old = {"repo": project.repo_full_name, "branch": project.branch, "private": project.private}
    # named after its main repo, unless someone gave it another name
    named = project.name == project.repo_full_name.split("/", 1)[1]
    try:
        await _projects().set_main(project.id, chosen["repo"].split("/", 1)[1] if named else project.name, chosen,
                                   [old, *[x for x in project.linked if x is not chosen]])
    except DuplicateProject as e:
        raise KohdaError(409, "already_onboarded", f"{chosen['repo']} ({chosen['branch']}) is already the main repo of another project here.") from e
    return await _view(await _projects().project(ws.id, project.id) or project)
