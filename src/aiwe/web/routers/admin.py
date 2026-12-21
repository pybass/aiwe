"""The admin pages: the users, the agents, taskwe and the agents that answer there, voxo, and the software of the server."""

from fastapi import APIRouter
from fastapi.requests import Request
from fastapi.responses import HTMLResponse, RedirectResponse

from aiwe.core.api import Api
from aiwe.web.form import Form
from aiwe.web.templating import templates


def create_router(api: Api) -> APIRouter:  # noqa: PLR0915 -- the routes of the pages are closures over `api`, all in this function
    """The router of the admin pages; the routes act for the signed-in user in `request.state.user`."""
    router = APIRouter(prefix="/admin")

    @router.get("/users", response_class=HTMLResponse)
    def users_page(request: Request) -> HTMLResponse:
        """Every user, with the forms that change one and the form for a new user."""
        return templates.TemplateResponse(request, "admin/users.html", {"users": api.list_users(request.state.user)})

    @router.post("/users")
    def user_create(request: Request, form: Form) -> RedirectResponse:
        """Add a user."""
        # A browser posts a checkbox only when it is checked.
        api.create_user(request.state.user, form.get("username", ""), form.get("password", ""), "can_create_projects" in form)
        return RedirectResponse("/admin/users", status_code=303)

    @router.post("/users/{username}/can-create-projects")
    def user_set_can_create_projects(request: Request, username: str, form: Form) -> RedirectResponse:
        """Say whether the user may create projects: they may when the checkbox `value` is checked."""
        api.set_can_create_projects(request.state.user, username, "value" in form)
        return RedirectResponse("/admin/users", status_code=303)

    @router.post("/users/{username}/password")
    def user_set_password(request: Request, username: str, form: Form) -> RedirectResponse:
        """Set the user's password and sign them out everywhere."""
        api.set_user_password(request.state.user, username, form.get("password", ""))
        return RedirectResponse("/admin/users", status_code=303)

    @router.post("/users/{username}/delete")
    def user_delete(request: Request, username: str) -> RedirectResponse:
        """Delete the user."""
        api.delete_user(request.state.user, username)
        return RedirectResponse("/admin/users", status_code=303)

    @router.get("/agents", response_class=HTMLResponse)
    def agents_page(request: Request) -> HTMLResponse:
        """Every agent, with what it writes with in the app and the users it is open to."""
        user = request.state.user
        agents = api.list_agents(user)
        context = {
            "agents": agents,
            "model_settings": {agent.name: api.get_app_model_setting(user, agent.name) for agent in agents},
            # By agent name: the usernames the agent is open to.
            "open_to": {
                agent.name: [username for username, is_open in api.list_agent_access(user, agent.name).items() if is_open]
                for agent in agents
            },
        }
        return templates.TemplateResponse(request, "admin/agents.html", context)

    # Not under `/agents/`: there `new` would be taken for the name of an agent.
    @router.get("/new-agent", response_class=HTMLResponse)
    def agent_new_page(request: Request) -> HTMLResponse:
        """The form for a new agent."""
        return templates.TemplateResponse(request, "admin/agent_new.html")

    # Not under `/agents/`: there `reload-models` would be taken for the name of an agent.
    @router.post("/reload-models", response_class=HTMLResponse)
    def models_reload(request: Request) -> HTMLResponse:
        """Ask the CLI of every agent again which models it offers, and show what changed; it may take a minute."""
        # Rendered here, not after a redirect: the result is stored nowhere.
        context = {"reloads": api.reload_models(request.state.user)}
        return templates.TemplateResponse(request, "admin/models_reload.html", context)

    @router.post("/agents")
    def agent_create(request: Request, form: Form) -> RedirectResponse:
        """Add an agent and open its page: the agent is open to no user until the admin opens it there."""
        agent = api.create_agent(request.state.user, form.get("kind", ""), form.get("name", ""), form.get("options", ""))
        return RedirectResponse(f"/admin/agents/{agent.name}", status_code=303)

    @router.get("/agents/{agent_name}", response_class=HTMLResponse)
    def agent_page(request: Request, agent_name: str) -> HTMLResponse:
        """One agent: the forms that change it, open it to users and set what it writes with.

        Under them are the buttons that make it the default agent and delete it.
        """
        user = request.state.user
        context = {
            "agent": api.get_agent(user, agent_name),
            "agent_access": api.list_agent_access(user, agent_name),
            "model_setting": api.get_app_model_setting(user, agent_name),
        }
        return templates.TemplateResponse(request, "admin/agent.html", context)

    @router.post("/agents/{agent_name}")
    def agent_update(request: Request, agent_name: str, form: Form) -> RedirectResponse:
        """Change the agent."""
        api.update_agent(request.state.user, agent_name, form.get("name", ""), form.get("options", ""))
        return RedirectResponse("/admin/agents", status_code=303)

    @router.post("/agents/{agent_name}/access")
    def agent_set_access(request: Request, agent_name: str, form: Form) -> RedirectResponse:
        """Open the agent to the users whose checkbox is checked, and close it to the others.

        A checkbox is named by its username.
        """
        user = request.state.user
        for username, is_open in api.list_agent_access(user, agent_name).items():
            if (username in form) != is_open:
                api.set_agent_access(user, agent_name, username, username in form)
        return RedirectResponse(f"/admin/agents/{agent_name}", status_code=303)

    @router.post("/agents/{agent_name}/model")
    def agent_set_model(request: Request, agent_name: str, form: Form) -> RedirectResponse:
        """Set what the agent writes with in the app; the empty `model` leaves it to the choice of its CLI."""
        api.set_app_model_setting(request.state.user, agent_name, form.get("model"), form.get("effort"))
        return RedirectResponse(f"/admin/agents/{agent_name}", status_code=303)

    @router.post("/agents/{agent_name}/default")
    def agent_set_default(request: Request, agent_name: str) -> RedirectResponse:
        """Make the agent the default agent of the app: a new chat starts on it in a project that names none."""
        api.set_app_default_agent(request.state.user, agent_name)
        return RedirectResponse(f"/admin/agents/{agent_name}", status_code=303)

    @router.post("/agents/{agent_name}/delete")
    def agent_delete(request: Request, agent_name: str) -> RedirectResponse:
        """Delete the agent."""
        api.delete_agent(request.state.user, agent_name)
        return RedirectResponse("/admin/agents", status_code=303)

    @router.post("/agents/{agent_name}/check", response_class=HTMLResponse)
    def agent_check(request: Request, agent_name: str) -> HTMLResponse:
        """Check that the agent works and show what the check gave; it may take a minute."""
        # Rendered here, not after a redirect: the result is stored nowhere.
        context = {
            "agent": api.get_agent(request.state.user, agent_name),
            "check": api.check_agent(request.state.user, agent_name),
        }
        return templates.TemplateResponse(request, "admin/agent_check.html", context)

    @router.get("/taskwe", response_class=HTMLResponse)
    def taskwe_page(request: Request) -> HTMLResponse:
        """The form that sets taskwe, whether it answers, and every user with the agent that answers them there."""
        user = request.state.user
        agents = api.list_agents(user)
        access = {agent.name: api.list_agent_access(user, agent.name) for agent in agents}
        models = {agent.name: api.get_app_model_setting(user, agent.name).models for agent in agents}
        taskwe_agents = api.list_taskwe_agents(user)
        context = {
            "taskwe": api.get_taskwe_state(user),
            "taskwe_agents": taskwe_agents,
            # By username, then by the name of each agent open to the user: the models it offers.
            "open_models": {
                username: {agent.name: models[agent.name] for agent in agents if access[agent.name].get(username)}
                for username in taskwe_agents
            },
        }
        return templates.TemplateResponse(request, "admin/taskwe.html", context)

    @router.post("/taskwe")
    def taskwe_set(request: Request, form: Form) -> RedirectResponse:
        """Set the address of taskwe and the token the two apps share; both empty turn taskwe off."""
        api.set_taskwe_connection(request.state.user, form.get("url", ""), form.get("token", ""))
        return RedirectResponse("/admin/taskwe", status_code=303)

    @router.post("/taskwe/{username}")
    def taskwe_set_agent(request: Request, username: str, form: Form) -> RedirectResponse:
        """Set what answers the user in taskwe; the empty `agent_model` closes the chat of taskwe to them."""
        # One list picks both: the name of an agent has no space.
        agent_name, _, model = form.get("agent_model", "").partition(" ")
        api.set_taskwe_agent(request.state.user, username, agent_name or None, model, form.get("effort"))
        return RedirectResponse("/admin/taskwe", status_code=303)

    @router.get("/voxo", response_class=HTMLResponse)
    def voxo_page(request: Request) -> HTMLResponse:
        """The form that sets voxo, and whether a dictation can start: the speech models, or why none can."""
        return templates.TemplateResponse(request, "admin/voxo.html", {"dictation": api.get_dictation_state(request.state.user)})

    @router.post("/voxo")
    def voxo_set(request: Request, form: Form) -> RedirectResponse:
        """Set the address and the token of voxo; both empty turn dictation off."""
        api.set_voxo(request.state.user, form.get("url", ""), form.get("token", ""))
        return RedirectResponse("/admin/voxo", status_code=303)

    @router.get("/software", response_class=HTMLResponse)
    def software_page(request: Request) -> HTMLResponse:
        """The programs the app and its agents run on the server, and which of them are missing."""
        user = request.state.user
        context = {"software": api.list_software(user), "search_path": api.get_search_path(user)}
        return templates.TemplateResponse(request, "admin/software.html", context)

    @router.post("/software/{cli}/update", response_class=HTMLResponse)
    def software_update(request: Request, cli: str) -> HTMLResponse:
        """Update the CLI `claude` or `codex` and show what its update command printed; it may take minutes."""
        # Rendered here, not after a redirect: the result is stored nowhere.
        context = {"cli": cli, "update": api.update_cli(request.state.user, cli)}
        return templates.TemplateResponse(request, "admin/software_update.html", context)

    return router
