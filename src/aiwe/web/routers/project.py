"""The project pages: the user's projects, the form for a new one, the page of one project, and its settings."""

from fastapi import APIRouter
from fastapi.requests import Request
from fastapi.responses import HTMLResponse, RedirectResponse

from aiwe.core.api import Api
from aiwe.core.db.models import ProjectRole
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

    # Not under `/projects/`: there `new` would be taken for the dirname of a project.
    @router.get("/new-project", response_class=HTMLResponse)
    def project_new_page(request: Request) -> HTMLResponse:
        """The form for a new project."""
        return templates.TemplateResponse(request, "project/project_new.html")

    @router.post("/projects")
    def project_create(request: Request, form: Form) -> RedirectResponse:
        """Create a project and open it."""
        project_dirname = form.get("dirname", "")
        api.create_project(request.state.user, project_dirname, form.get("title", ""))
        return RedirectResponse(f"/projects/{project_dirname}", status_code=303)

    @router.get("/projects/{project_dirname}", response_class=HTMLResponse)
    def project_page(request: Request, project_dirname: str) -> HTMLResponse:
        """The front page of one project of the user: it shows its `README.md`, and no file when it has none."""
        current_user = request.state.user
        # `front` tells the frame it is the front page: the header names no file there, and a phone lists the chats.
        context = {**project_frame(api, request, project_dirname), "front": True}
        if any(entry.path == "README.md" and not entry.is_dir for entry in api.list_files(current_user, project_dirname)):
            context["file"] = api.get_file(current_user, project_dirname, "README.md")
            return templates.TemplateResponse(request, "file/file.html", context)
        return templates.TemplateResponse(request, "project/project.html", context)

    @router.get("/projects/{project_dirname}/settings/title", response_class=HTMLResponse)
    def title_page(request: Request, project_dirname: str) -> HTMLResponse:
        """The Title and folder name page of the project's settings: the two, each in a form that changes it."""
        current_user = request.state.user
        context = {
            "project": api.get_project(current_user, project_dirname),
            "role": api.get_project_role(current_user, project_dirname),
        }
        return templates.TemplateResponse(request, "project/title.html", context)

    @router.post("/projects/{project_dirname}/settings/title")
    def title_set(request: Request, project_dirname: str, form: Form) -> RedirectResponse:
        """Give the project a new title."""
        api.set_project_title(request.state.user, project_dirname, form.get("title", ""))
        return RedirectResponse(f"/projects/{project_dirname}/settings/title", status_code=303)

    @router.post("/projects/{project_dirname}/settings/dirname")
    def dirname_set(request: Request, project_dirname: str, form: Form) -> RedirectResponse:
        """Give the project a new dirname, and open the page at its new address."""
        new_dirname = form.get("dirname", "")
        api.set_project_dirname(request.state.user, project_dirname, new_dirname)
        return RedirectResponse(f"/projects/{new_dirname}/settings/title", status_code=303)

    @router.get("/projects/{project_dirname}/settings/access", response_class=HTMLResponse)
    def access_page(request: Request, project_dirname: str) -> HTMLResponse:
        """The Access page of the project's settings: every user with their role, and the forms that change it."""
        current_user = request.state.user
        context = {
            "project": api.get_project(current_user, project_dirname),
            "role": api.get_project_role(current_user, project_dirname),
            "roles": api.list_project_access(current_user, project_dirname),
            "all_roles": list(ProjectRole),
        }
        return templates.TemplateResponse(request, "project/access.html", context)

    @router.post("/projects/{project_dirname}/settings/access")
    def access_set(request: Request, project_dirname: str, form: Form) -> RedirectResponse:
        """Set the role of one user in the project; the `role` `none` takes their access away."""
        # `none` is a value of its own: a form with no `role`, such as one a page of an older version posts, must fail
        # and not take the access away.
        role = form.get("role", "")
        api.set_project_access(request.state.user, project_dirname, form.get("username", ""), None if role == "none" else role)
        return RedirectResponse(f"/projects/{project_dirname}/settings/access", status_code=303)

    @router.get("/projects/{project_dirname}/settings/agents", response_class=HTMLResponse)
    def agents_page(request: Request, project_dirname: str) -> HTMLResponse:
        """The Agents page of the project's settings: the agent a new chat starts on, and what each agent writes with."""
        current_user = request.state.user
        agents = api.list_project_agents(current_user, project_dirname)
        context = {
            "project": api.get_project(current_user, project_dirname),
            "role": api.get_project_role(current_user, project_dirname),
            "agents": agents,
            # By agent name: what the agent writes with in the project, and the models the page offers for it.
            "model_settings": {
                agent.name: api.get_project_model_setting(current_user, project_dirname, agent.name) for agent in agents
            },
        }
        return templates.TemplateResponse(request, "project/agents.html", context)

    @router.post("/projects/{project_dirname}/settings/agents")
    def default_agent_set(request: Request, project_dirname: str, form: Form) -> RedirectResponse:
        """Name the agent a new chat of the project starts on; the empty `agent_name` names none."""
        api.set_project_default_agent(request.state.user, project_dirname, form.get("agent_name"))
        return RedirectResponse(f"/projects/{project_dirname}/settings/agents", status_code=303)

    @router.post("/projects/{project_dirname}/settings/agents/{agent_name}/model")
    def model_set(request: Request, project_dirname: str, agent_name: str, form: Form) -> RedirectResponse:
        """Set what an agent writes with in the project; the empty `model` leaves it to the default."""
        api.set_project_model_setting(request.state.user, project_dirname, agent_name, form.get("model"), form.get("effort"))
        return RedirectResponse(f"/projects/{project_dirname}/settings/agents", status_code=303)

    return router
