"""The chats of a project around its pages: their list, the bar of a chat, a title, the pin, the finish, the trash."""

from fastapi import APIRouter
from fastapi.requests import Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from aiwe.core.api import Api
from aiwe.core.db.models import ChatKey
from aiwe.web.form import Form
from aiwe.web.project_frame import refresh_panes
from aiwe.web.templating import templates


def create_router(api: Api) -> APIRouter:
    """The router of the list of chats; every route acts for the signed-in user in `request.state.user`."""
    router = APIRouter()

    @router.get("/projects/{project_dirname}/chats", response_class=HTMLResponse)
    def chat_list(request: Request, project_dirname: str, current: int | None = None) -> HTMLResponse:
        """The chats of a project as the chats pane lists them, each with its mark.

        The pane fetches them when a title or a mark may have changed, and every second while an agent works in the
        project. `current` is the number of the chat the page shows: the list sets it apart.
        """
        current_user = request.state.user
        context = {
            "project": api.get_project(current_user, project_dirname),
            "chats": api.list_chats(current_user, project_dirname),
            "marks": api.list_chat_marks(current_user, project_dirname),
            "role": api.get_project_role(current_user, project_dirname),
            "current_chat_number": current,
        }
        return templates.TemplateResponse(request, "project/chats.html", context)

    @router.get("/projects/{project_dirname}/chats/{chat_number:int}/title", response_class=HTMLResponse)
    def chat_title(request: Request, project_dirname: str, chat_number: int) -> HTMLResponse:
        """The title of a chat for the header and the tab of its page, which fetches it when a title has changed."""
        context = {"chat": api.get_chat(request.state.user, ChatKey(project_dirname, chat_number))}
        return templates.TemplateResponse(request, "chat/title.html", context)

    @router.get("/projects/{project_dirname}/chats/{chat_number:int}/bar", response_class=HTMLResponse)
    def chat_bar(request: Request, project_dirname: str, chat_number: int) -> HTMLResponse:
        """The bar over the form of a chat page, which fetches it when the title, the finish or the mark may have changed."""
        current_user = request.state.user
        chat_key = ChatKey(project_dirname, chat_number)
        context = {
            "chat": api.get_chat(current_user, chat_key),
            "marks": api.list_chat_marks(current_user, project_dirname),
            "role": api.get_project_role(current_user, project_dirname),
            "side_chats": api.list_side_chats(current_user, chat_key),
        }
        return templates.TemplateResponse(request, "chat/bar.html", context)

    @router.post("/projects/{project_dirname}/chats/{chat_number:int}/title")
    def chat_rename(request: Request, project_dirname: str, chat_number: int, form: Form) -> Response:
        """Rename a chat from its menu; the page then fetches the titles it shows."""
        api.set_chat_title(request.state.user, ChatKey(project_dirname, chat_number), form.get("title", ""))
        return Response(headers=refresh_panes("chats"))

    @router.post("/projects/{project_dirname}/chats/{chat_number:int}/trash")
    def chat_trash(request: Request, project_dirname: str, chat_number: int) -> Response:
        """Put a chat in the trash, from its menu.

        The menu of the chat the page shows posts a plain form: the page of its project opens in place of the chat.
        The menu of any other chat posts by htmx: the page stays and fetches the list of chats again.
        """
        api.trash_chat(request.state.user, ChatKey(project_dirname, chat_number))
        if "HX-Request" in request.headers:
            return Response(headers=refresh_panes("chats"))
        return RedirectResponse(f"/projects/{project_dirname}", status_code=303)

    @router.post("/projects/{project_dirname}/chats/{chat_number:int}/restore")
    def chat_restore(request: Request, project_dirname: str, chat_number: int) -> Response:
        """Take a chat out of the trash, from its menu or from the line in place of the form of its page.

        The page of the chat posts a plain form and is shown anew, with the form that sends a message. The menu of a
        chat the page does not show posts by htmx: the page stays and fetches the list of chats again.
        """
        api.restore_chat(request.state.user, ChatKey(project_dirname, chat_number))
        if "HX-Request" in request.headers:
            return Response(headers=refresh_panes("chats"))
        return RedirectResponse(f"/projects/{project_dirname}/chats/{chat_number}", status_code=303)

    @router.post("/projects/{project_dirname}/chats/{chat_number:int}/pin")
    def chat_pin(request: Request, project_dirname: str, chat_number: int) -> Response:
        """Pin a chat from its menu, by htmx: the page stays and fetches the list of chats again."""
        api.pin_chat(request.state.user, ChatKey(project_dirname, chat_number))
        return Response(headers=refresh_panes("chats"))

    @router.post("/projects/{project_dirname}/chats/{chat_number:int}/unpin")
    def chat_unpin(request: Request, project_dirname: str, chat_number: int) -> Response:
        """Unpin a chat from its menu, by htmx: the page stays and fetches the list of chats again."""
        api.unpin_chat(request.state.user, ChatKey(project_dirname, chat_number))
        return Response(headers=refresh_panes("chats"))

    @router.post("/projects/{project_dirname}/chats/{chat_number:int}/finish")
    def chat_finish(request: Request, project_dirname: str, chat_number: int) -> Response:
        """Finish a chat from its menu or the bar of its page, by htmx: the page stays and fetches the list of chats again."""
        api.finish_chat(request.state.user, ChatKey(project_dirname, chat_number))
        return Response(headers=refresh_panes("chats"))

    @router.post("/projects/{project_dirname}/chats/{chat_number:int}/reopen")
    def chat_reopen(request: Request, project_dirname: str, chat_number: int) -> Response:
        """Reopen a chat from its menu or the bar of its page, by htmx: the page stays and fetches the list of chats again."""
        api.reopen_chat(request.state.user, ChatKey(project_dirname, chat_number))
        return Response(headers=refresh_panes("chats"))

    return router
