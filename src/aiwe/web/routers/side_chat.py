"""The side chats of a chat: the commands that open one, its page with the form that writes the next message, and its deletion."""

from fastapi import APIRouter, HTTPException
from fastapi.requests import Request
from fastapi.responses import HTMLResponse, Response

from aiwe.core.api import Api
from aiwe.core.db.models import (
    AnswerStatus,
    ChatKey,
    ProjectRole,
    SideChat,
    SideChatCommand,
    SideChatKey,
    SideMessage,
    SideMessageKey,
    User,
)
from aiwe.web.form import Form
from aiwe.web.project_frame import project_frame, refresh_panes
from aiwe.web.templating import templates


def create_router(api: Api) -> APIRouter:
    """The router of the side chats; every route acts for the signed-in user in `request.state.user`."""
    router = APIRouter()

    def answer_parts(current_user: User, side_chat: SideChat, messages: list[SideMessage]) -> dict[str, object]:
        """What `side_chat/answer.html` shows of the answers to *messages*, all of *side_chat*, besides the messages."""
        setting = api.get_chat_model_setting(current_user, side_chat.key.chat_key, side_chat.agent_name)
        role = api.get_project_role(current_user, side_chat.project_dirname)
        return {
            "side_chat": side_chat,
            "agent_kinds": {agent.name: agent.kind for agent in api.list_project_agents(current_user, side_chat.project_dirname)},
            # By the number of a message: what the agent has done so far to answer it.
            "steps": {
                message.side_message_number: api.list_side_steps(current_user, message.key)
                for message in messages
                if message.status == AnswerStatus.WRITING
            },
            "model_titles": {model.name: model.title for model in setting.models},
            "can_write": role.covers(ProjectRole.MANAGER if side_chat.key.chat_key.is_project_chat else ProjectRole.WRITER),
        }

    @router.post("/projects/{project_dirname}/chats/{chat_number:int}/commands/{command}")
    def command_run(request: Request, project_dirname: str, chat_number: int, command: SideChatCommand, form: Form) -> Response:
        """Run a command on a chat, with the text written after it, and open the side chat where its agent answers."""
        agent_name = form.get("agent_name")
        if agent_name is None:
            raise HTTPException(status_code=400, detail="pick an agent")
        if "upload" in form:  # the files of a message; the script of the form refuses them before they go
            raise HTTPException(status_code=400, detail="a command takes no files")
        text = form.get("text", "").replace("\r\n", "\n")  # a browser posts the line breaks of a textarea as CRLF
        key = api.open_side_chat(request.state.user, ChatKey(project_dirname, chat_number), command, agent_name, text)
        # htmx posted the form: it opens the side chat
        return Response(
            headers={"HX-Redirect": f"/projects/{project_dirname}/chats/{chat_number}/side-chats/{key.side_chat_number}"}
        )

    @router.get(
        "/projects/{project_dirname}/chats/{chat_number:int}/side-chats/{side_chat_number:int}", response_class=HTMLResponse
    )
    def side_chat_page(request: Request, project_dirname: str, chat_number: int, side_chat_number: int) -> HTMLResponse:
        """One side chat: its messages with their answers, and the form that writes the next message."""
        current_user = request.state.user
        side_chat = api.get_side_chat(current_user, SideChatKey(project_dirname, chat_number, side_chat_number))
        messages = api.list_side_messages(current_user, side_chat.key)
        context = {
            **project_frame(api, request, project_dirname),
            **answer_parts(current_user, side_chat, messages),
            # Not `chat`: the frame would take the page for that of the chat itself.
            "main_chat": api.get_chat(current_user, side_chat.key.chat_key),
            "messages": messages,
            "agent_open": any(agent.name == side_chat.agent_name for agent in api.list_open_agents(current_user)),
        }
        return templates.TemplateResponse(request, "side_chat/side_chat.html", context)

    @router.post("/projects/{project_dirname}/chats/{chat_number:int}/side-chats/{side_chat_number:int}/messages")
    def side_message_send(
        request: Request, project_dirname: str, chat_number: int, side_chat_number: int, form: Form
    ) -> Response:
        """Send the user's next message to the agent of the side chat, and show the page anew."""
        text = form.get("text", "").replace("\r\n", "\n")  # a browser posts the line breaks of a textarea as CRLF
        api.send_side_message(request.state.user, SideChatKey(project_dirname, chat_number, side_chat_number), text)
        url = f"/projects/{project_dirname}/chats/{chat_number}/side-chats/{side_chat_number}"
        return Response(headers={"HX-Redirect": url})

    @router.post("/projects/{project_dirname}/chats/{chat_number:int}/side-chats/{side_chat_number:int}/delete")
    def side_chat_delete(request: Request, project_dirname: str, chat_number: int, side_chat_number: int) -> Response:
        """Delete the side chat, and open its main chat."""
        api.delete_side_chat(request.state.user, SideChatKey(project_dirname, chat_number, side_chat_number))
        return Response(headers={"HX-Redirect": f"/projects/{project_dirname}/chats/{chat_number}"})

    @router.get(
        "/projects/{project_dirname}/chats/{chat_number:int}/side-chats/{side_chat_number:int}/messages/{side_message_number:int}",
        response_class=HTMLResponse,
    )
    def side_answer_part(
        request: Request, project_dirname: str, chat_number: int, side_chat_number: int, side_message_number: int
    ) -> HTMLResponse:
        """The answer to one message as the page shows it, which fetches it every second while the agent writes."""
        current_user = request.state.user
        message = api.get_side_message(
            current_user, SideMessageKey(project_dirname, chat_number, side_chat_number, side_message_number)
        )
        side_chat = api.get_side_chat(current_user, message.key.side_chat_key)
        context = {"message": message, **answer_parts(current_user, side_chat, [message])}
        # The last fetch of an answer that ended: its agent may have changed files.
        panes = [] if message.status == AnswerStatus.WRITING else ["files"]
        return templates.TemplateResponse(request, "side_chat/answer.html", context, headers=refresh_panes(*panes))

    @router.post(
        "/projects/{project_dirname}/chats/{chat_number:int}/side-chats/{side_chat_number:int}"
        "/messages/{side_message_number:int}/stop",
        response_class=HTMLResponse,
    )
    def side_answer_stop(
        request: Request, project_dirname: str, chat_number: int, side_chat_number: int, side_message_number: int
    ) -> HTMLResponse:
        """Stop the agent that writes the answer, and give the answer as it is now: `writing` until the agent is gone."""
        key = SideMessageKey(project_dirname, chat_number, side_chat_number, side_message_number)
        api.stop_side_answer(request.state.user, key)
        return side_answer_part(request, project_dirname, chat_number, side_chat_number, side_message_number)

    return router
