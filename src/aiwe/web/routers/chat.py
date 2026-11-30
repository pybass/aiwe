"""The page of one chat: its messages and proposals, the form that writes them, and the lists that set the models of agents."""

from fastapi import APIRouter, HTTPException
from fastapi.requests import Request
from fastapi.responses import HTMLResponse, Response

from aiwe.core.api import Api
from aiwe.core.db.models import Agent, Answer, Chat, MessageStatus, User, UserMessage
from aiwe.web.form import Files, Form
from aiwe.web.project_frame import project_frame, refresh_panes
from aiwe.web.templating import templates


def create_router(api: Api) -> APIRouter:  # noqa: PLR0915 -- the routes of a page are closures over `api`, all in this function
    """The router of the chat pages; every route acts for the signed-in user in `request.state.user`."""
    router = APIRouter()

    def answer_parts(current_user: User, chat: Chat, answers: list[Answer]) -> dict[str, object]:
        """What `message.html` shows of *answers* of *chat* besides their text.

        The talk of each, the steps of the agents that write, the names of the models, and the user's level in the
        project: it decides whether the user may stop them.
        """
        talks = {answer.id: api.list_talk(current_user, answer.id) for answer in answers}
        shown = [*answers, *(part for talk in talks.values() for part in talk)]
        writing = [answer for answer in shown if answer.status == MessageStatus.WRITING]
        return {
            "talks": talks,
            "steps": {answer.id: api.list_steps(current_user, answer.id) for answer in writing},
            # By agent id: the name of each model the agent's CLI offers now, by the id an answer keeps.
            "model_names": {
                agent_id: {model.id: model.name for model in api.get_chat_model_setting(current_user, chat.id, agent_id).models}
                for agent_id in {answer.agent_id for answer in shown}
            },
            "access": api.get_project_access(current_user, chat.project_slug),
        }

    def message_list(
        current_user: User, chat: Chat, messages: list[UserMessage | Answer], agents: list[Agent]
    ) -> dict[str, object]:
        """What `messages.html` shows: *messages*, all those of *chat*, with the names of *agents* on them, and its proposals."""
        answers = [message for message in messages if isinstance(message, Answer)]
        return {
            "chat": chat,
            "messages": messages,
            **answer_parts(current_user, chat, answers),
            "agent_names": {agent.id: agent.name for agent in agents},
            "writers": {answer.id: answer.agent_id for answer in answers},  # by answer id: the agent that wrote it
            "proposals": api.list_proposals(current_user, chat.id),
            "can_send": bool(api.list_open_agents(current_user)),  # with full access the user may then send a proposal
        }

    def message_list_part(request: Request, chat_id: int) -> HTMLResponse:
        """The messages and the proposals of the chat as they are now: the answer to a form that wrote one.

        The files pane then gets the uploads. The chats pane gets the mark of the chat and its place in the list.
        """
        current_user = request.state.user
        chat = api.get_chat(current_user, chat_id)
        context = message_list(
            current_user, chat, api.list_messages(current_user, chat_id), api.list_project_agents(current_user, chat.project_slug)
        )
        return templates.TemplateResponse(request, "chat/messages.html", context, headers=refresh_panes("files", "chats"))

    @router.get("/chats/{chat_id}", response_class=HTMLResponse)
    def chat_page(request: Request, chat_id: int) -> HTMLResponse:
        """One chat: its messages and proposals, and the form that writes one. The chat is read from then on."""
        current_user = request.state.user
        chat = api.get_chat(current_user, chat_id)
        api.mark_chat_read(current_user, chat_id)  # before the chats pane is read, so it shows this chat as read
        messages = api.list_messages(current_user, chat_id)
        agents = api.list_project_agents(current_user, chat.project_slug)
        open_agents = api.list_open_agents(current_user)
        last_agent_id = next((message.agent_id for message in reversed(messages) if isinstance(message, Answer)), None)
        default_agent_id = api.get_project(current_user, chat.project_slug).default_agent_id
        # The form starts on the agent written to last in this chat. A chat with no answer starts on the default agent
        # of its project, else on the default agent of the app.
        start_id = last_agent_id or default_agent_id or next((agent.id for agent in agents if agent.is_default), None)
        context = {
            **project_frame(api, current_user, chat.project_slug),
            **message_list(current_user, chat, messages, agents),
            "agents": agents,
            "open_agents": open_agents,  # the form offers only these
            # None when that agent is not open to the user: the form then starts on no agent, and the user picks one.
            "picked_id": start_id if any(agent.id == start_id for agent in open_agents) else None,
            # By agent id: what the agent writes with in this chat, and the models the page offers for it.
            "model_settings": {agent.id: api.get_chat_model_setting(current_user, chat_id, agent.id) for agent in agents},
            # The models a dictation can use now. With none the form has no microphone.
            "speech_models": api.list_speech_models(current_user),
        }
        return templates.TemplateResponse(request, "chat/chat.html", context)

    @router.get("/messages/{message_id}", response_class=HTMLResponse)
    def message_part(request: Request, message_id: int, untitled: bool = False) -> HTMLResponse:
        """One message as the chat page shows it; an answer an agent still writes fetches it every second.

        `untitled` says the chat had no title when the page last drew the answer. The fetch of an answer that ended
        marks the chat read.
        """
        current_user = request.state.user
        message = api.get_message(current_user, message_id)
        chat = api.get_chat(current_user, message.chat_id)
        # The answer a message of the user was added to, when it was added to one.
        added_to = None
        if isinstance(message, UserMessage) and message.added_to_id is not None:
            added_to = api.get_message(current_user, message.added_to_id)
        context = {
            "message": message,
            "chat": chat,
            **answer_parts(current_user, chat, [message] if isinstance(message, Answer) else []),
            "agent_names": {agent.id: agent.name for agent in api.list_project_agents(current_user, chat.project_slug)},
            "writers": {added_to.id: added_to.agent_id} if isinstance(added_to, Answer) else {},
        }
        # An answer that ended: this is the last fetch of it. Its agent may have changed files. The page that fetches
        # it shows it, so the chat is read, and the chats pane drops the mark it has for the chat.
        ended = isinstance(message, Answer) and message.status != MessageStatus.WRITING
        if ended:
            api.mark_chat_read(current_user, chat.id)
        # The agent named the chat since the last fetch. The answer drawn now no longer says `untitled`.
        named = untitled and bool(chat.title)
        panes = [pane for pane, changed in (("files", ended), ("chats", ended or named)) if changed]
        return templates.TemplateResponse(request, "chat/message.html", context, headers=refresh_panes(*panes))

    @router.post("/messages/{message_id}/stop", response_class=HTMLResponse)
    def message_stop(request: Request, message_id: int) -> HTMLResponse:
        """Stop the agent that writes the answer, and give the answer as it is now: still `writing` until the agent is gone."""
        api.stop_message(request.state.user, message_id)
        return message_part(request, message_id)

    @router.post("/chats/{chat_id}/messages", response_class=HTMLResponse)
    def message_send(request: Request, chat_id: int, form: Form, files: Files) -> HTMLResponse:
        """Send the user's message to an agent, with the files added to it, and give the list of the chat as it is then.

        When the form holds a proposal, that proposal is sent as the message, with the text of the form.
        """
        current_user = request.state.user
        agent_id = form.get("agent_id", "")
        if not agent_id.isdecimal():
            raise HTTPException(status_code=400, detail="pick an agent")
        text = form.get("text", "").replace("\r\n", "\n")  # a browser posts the line breaks of a textarea as CRLF
        proposal_id = _held_proposal_id(form)
        if proposal_id is None:
            api.send_message(current_user, chat_id, int(agent_id), text, files)
        else:
            api.send_proposal(current_user, proposal_id, int(agent_id), text, files)
        return message_list_part(request, chat_id)

    @router.post("/chats/{chat_id}/proposals", response_class=HTMLResponse)
    def proposal_write(request: Request, chat_id: int, form: Form, files: Files) -> HTMLResponse:
        """Add the user's proposal to the chat, with its files, and give the list of the chat as it is then.

        When the form holds a proposal of the user, that proposal gets the text of the form, and nothing else of it changes.
        """
        text = form.get("text", "").replace("\r\n", "\n")  # a browser posts the line breaks of a textarea as CRLF
        proposal_id = _held_proposal_id(form)
        if proposal_id is None:
            api.create_proposal(request.state.user, chat_id, text, files)
        else:
            api.update_proposal(request.state.user, proposal_id, text)
        return message_list_part(request, chat_id)

    @router.post("/proposals/{proposal_id}/delete")
    def proposal_delete(request: Request, proposal_id: int) -> Response:
        """Delete a proposal, as its author does, or decline it; the page drops it, and fetches the marks of the chats again."""
        api.delete_proposal(request.state.user, proposal_id)
        return Response(headers=refresh_panes("chats"))

    @router.post("/chats/{chat_id}/agents/{agent_id}/model", response_class=HTMLResponse)
    def model_set(request: Request, chat_id: int, agent_id: int, form: Form) -> HTMLResponse:
        """Set what an agent writes with in the chat, and give the lists of every agent as they are then.

        The empty `model` leaves it to the default.
        """
        api.set_chat_model_setting(request.state.user, chat_id, agent_id, form.get("model"), form.get("effort"))
        return templates.TemplateResponse(request, "chat/models.html", _model_lists(api, request.state.user, chat_id))

    return router


def _held_proposal_id(form: dict[str, str]) -> int | None:
    """The id of the proposal the posted form holds, from its field `proposal_id`; None for a form that holds none."""
    proposal_id = form.get("proposal_id")
    if proposal_id is None:
        return None
    if not proposal_id.isdecimal():
        raise HTTPException(status_code=400, detail="no such proposal")
    return int(proposal_id)


def _model_lists(api: Api, current_user: User, chat_id: int) -> dict[str, object]:
    """What `chat/models.html` shows: the chat, the agents of its project, and what each writes with in the chat."""
    chat = api.get_chat(current_user, chat_id)
    agents = api.list_project_agents(current_user, chat.project_slug)
    model_settings = {agent.id: api.get_chat_model_setting(current_user, chat_id, agent.id) for agent in agents}
    return {"chat": chat, "agents": agents, "model_settings": model_settings}
