"""The project pages: the user's projects, the form for a new one, the page of one project, and its settings."""

from fastapi import APIRouter, HTTPException
from fastapi.requests import Request
from fastapi.responses import HTMLResponse, RedirectResponse

from aiwe.core.api import Api
from aiwe.web.form import Form
from aiwe.web.project_frame import project_frame
from aiwe.web.templating import templates


def create_router(api: Api) -> APIRouter:
    """The router of the project pages; every route acts for the signed-in user in `request.state.user`."""
    router = APIRouter()

    @router.get("/", response_class=HTMLResponse)
    def projects_page(request: Request) -> HTMLResponse:
        """The user's projects."""
        return templates.TemplateResponse(request, "project/projects.html", {"projects": api.list_projects(request.state.user)})

    # Not under `/projects/`: there `new` would be taken for the slug of a project.
    @router.get("/new-project", response_class=HTMLResponse)
    def project_new_page(request: Request) -> HTMLResponse:
        """The form for a new project."""
        return templates.TemplateResponse(request, "project/project_new.html")

    @router.post("/projects")
    def project_create(request: Request, form: Form) -> RedirectResponse:
        """Create a project and open it."""
        project_slug = form.get("slug", "")
        api.create_project(request.state.user, project_slug, form.get("name", ""))
        return RedirectResponse(f"/projects/{project_slug}", status_code=303)

    @router.get("/projects/{project_slug}", response_class=HTMLResponse)
    def project_page(request: Request, project_slug: str) -> HTMLResponse:
        """The front page of one project of the user: it shows its `README.md`, and no file when it has none."""
        current_user = request.state.user
        # `front` tells the frame it is the front page: the header names no file there, and a phone lists the chats.
        context = {**project_frame(api, request, project_slug), "front": True}
        if any(entry.path == "README.md" and not entry.is_dir for entry in api.list_files(current_user, project_slug)):
            context["file"] = api.get_file(current_user, project_slug, "README.md")
            return templates.TemplateResponse(request, "file/file.html", context)
        return templates.TemplateResponse(request, "project/project.html", context)

    @router.get("/projects/{project_slug}/settings/name", response_class=HTMLResponse)
    def name_page(request: Request, project_slug: str) -> HTMLResponse:
        """The Name and slug page of the project's settings: the two, each in a form that changes it."""
        current_user = request.state.user
        context = {
            "project": api.get_project(current_user, project_slug),
            "access": api.get_project_access(current_user, project_slug),
        }
        return templates.TemplateResponse(request, "project/name.html", context)

    @router.post("/projects/{project_slug}/settings/name")
    def name_set(request: Request, project_slug: str, form: Form) -> RedirectResponse:
        """Give the project a new name."""
        api.rename_project(request.state.user, project_slug, form.get("name", ""))
        return RedirectResponse(f"/projects/{project_slug}/settings/name", status_code=303)

    @router.post("/projects/{project_slug}/settings/slug")
    def slug_set(request: Request, project_slug: str, form: Form) -> RedirectResponse:
        """Give the project a new slug, and open the page at its new address."""
        new_slug = form.get("slug", "")
        api.set_project_slug(request.state.user, project_slug, new_slug)
        return RedirectResponse(f"/projects/{new_slug}/settings/name", status_code=303)

    @router.get("/projects/{project_slug}/settings/access", response_class=HTMLResponse)
    def access_page(request: Request, project_slug: str) -> HTMLResponse:
        """The Access page of the project's settings: every user with their level, and the forms that change it."""
        current_user = request.state.user
        context = {
            "project": api.get_project(current_user, project_slug),
            "access": api.get_project_access(current_user, project_slug),
            "levels": api.list_project_access(current_user, project_slug),
        }
        return templates.TemplateResponse(request, "project/access.html", context)

    @router.post("/projects/{project_slug}/settings/access")
    def access_set(request: Request, project_slug: str, form: Form) -> RedirectResponse:
        """Set the level of one user in the project; the empty `level` takes their access away."""
        api.set_project_access(request.state.user, project_slug, form.get("username", ""), form.get("level"))
        return RedirectResponse(f"/projects/{project_slug}/settings/access", status_code=303)

    @router.get("/projects/{project_slug}/settings/agents", response_class=HTMLResponse)
    def agents_page(request: Request, project_slug: str) -> HTMLResponse:
        """The Agents page of the project's settings: the agent a new chat starts on, and what each agent writes with."""
        current_user = request.state.user
        agents = api.list_project_agents(current_user, project_slug)
        context = {
            "project": api.get_project(current_user, project_slug),
            "access": api.get_project_access(current_user, project_slug),
            "agents": agents,
            # By agent id: what the agent writes with in the project, and the models the page offers for it.
            "model_settings": {agent.id: api.get_project_model_setting(current_user, project_slug, agent.id) for agent in agents},
        }
        return templates.TemplateResponse(request, "project/agents.html", context)

    @router.post("/projects/{project_slug}/settings/agents")
    def default_agent_set(request: Request, project_slug: str, form: Form) -> RedirectResponse:
        """Name the agent a new chat of the project starts on; the empty `agent_id` names none."""
        agent_id = form.get("agent_id")
        if agent_id is not None and not agent_id.isdecimal():
            raise HTTPException(status_code=400, detail="pick an agent")
        api.set_default_agent(request.state.user, project_slug, None if agent_id is None else int(agent_id))
        return RedirectResponse(f"/projects/{project_slug}/settings/agents", status_code=303)

    @router.post("/projects/{project_slug}/settings/agents/{agent_id}/model")
    def model_set(request: Request, project_slug: str, agent_id: int, form: Form) -> RedirectResponse:
        """Set what an agent writes with in the project; the empty `model` leaves it to the default."""
        api.set_project_model_setting(request.state.user, project_slug, agent_id, form.get("model"), form.get("effort"))
        return RedirectResponse(f"/projects/{project_slug}/settings/agents", status_code=303)

    return router
