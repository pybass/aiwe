"""The page of one chat: its messages and proposals, the form that writes them, and the lists that set the models of agents.

Also the page of a new chat: the same form, which makes the chat with its first message or proposal.
"""

from dataclasses import replace

from fastapi import APIRouter, HTTPException
from fastapi.requests import Request
from fastapi.responses import HTMLResponse, Response

from aiwe.core.api import Api
from aiwe.core.db.models import (
    Agent,
    Answer,
    AnswerStatus,
    Chat,
    ChatKey,
    MessageKey,
    ProposalKey,
    SideChatCommand,
    User,
    UserMessage,
)
from aiwe.core.errors import NotFoundError
from aiwe.web.form import Form, FormUpload
from aiwe.web.project_frame import project_frame, refresh_panes
from aiwe.web.templating import templates


def create_router(api: Api) -> APIRouter:  # noqa: PLR0915 -- the routes of a page are closures over `api`, all in this function
    """The router of the chat pages; every route acts for the signed-in user in `request.state.user`."""
    router = APIRouter()

    def answer_parts(current_user: User, chat: Chat, answers: list[Answer]) -> dict[str, object]:
        """What `message.html` shows of *answers* of *chat* besides their text.

        The talk of each, the steps of the agents that write, what an answer waits for, the kinds of the agents, the titles of
        the models, and the user's role in the project: it decides whether the user may stop them.
        """
        # Both by the number of the answer: the answers are all of one chat.
        talks = {answer.message_number: api.list_talk(current_user, answer.key) for answer in answers}
        shown = [*answers, *(part for talk in talks.values() for part in talk)]
        writing = [answer for answer in shown if answer.status == AnswerStatus.WRITING]
        return {
            "talks": talks,
            "steps": {answer.message_number: api.list_steps(current_user, answer.key) for answer in writing},
            # What each waits for; None for one its agent writes now.
            "wait_reasons": {answer.message_number: api.get_wait_reason(current_user, answer.key) for answer in writing},
            "agent_kinds": {agent.name: agent.kind for agent in api.list_project_agents(current_user, chat.project_dirname)},
            # By agent name: the title of each model the agent's CLI offers now, by the name an answer keeps.
            "model_titles": {
                agent_name: {
                    model.name: model.title for model in api.get_chat_model_setting(current_user, chat.key, agent_name).models
                }
                for agent_name in {answer.agent_name for answer in shown}
            },
            "role": api.get_project_role(current_user, chat.project_dirname),
        }

    def message_list(current_user: User, chat: Chat, messages: list[UserMessage | Answer]) -> dict[str, object]:
        """What `messages.html` shows: *messages*, all those of *chat*, and its proposals."""
        answers = [message for message in messages if isinstance(message, Answer)]
        return {
            "chat": chat,
            "messages": messages,
            **answer_parts(current_user, chat, answers),
            # By the number of an answer: the agent that wrote it.
            "writers": {answer.message_number: answer.agent_name for answer in answers},
            "proposals": api.list_proposals(current_user, chat.key),
            "can_send": bool(api.list_open_agents(current_user)),  # a writer or a manager may then send a proposal
        }

    def message_list_part(request: Request, chat_key: ChatKey) -> HTMLResponse:
        """The messages and the proposals of the chat as they are now: the answer to a form that wrote one.

        The files pane then gets the uploads. The chats pane gets the mark of the chat and its place in the list.
        """
        current_user = request.state.user
        context = message_list(current_user, api.get_chat(current_user, chat_key), api.list_messages(current_user, chat_key))
        return templates.TemplateResponse(request, "chat/messages.html", context, headers=refresh_panes("files", "chats"))

    def form_parts(
        current_user: User, project_dirname: str, agents: list[Agent], last_agent_name: str | None
    ) -> dict[str, object]:
        """What `form.html` shows besides the models of the agents: *agents*, those of the project, and the one it starts on.

        Also the speech models and the commands of a chat.

        *last_agent_name* is the agent written to last in the chat; None for a chat with no answer, and for a new chat.
        """
        open_agents = api.list_open_agents(current_user)
        default_agent_name = api.get_project(current_user, project_dirname).default_agent_name
        # The form starts on the agent written to last in the chat. A chat with no answer starts on the default agent
        # of its project, else on the default agent of the app.
        start_name = last_agent_name or default_agent_name or next((agent.name for agent in agents if agent.is_default), None)
        return {
            "agents": agents,
            "open_agents": open_agents,  # the form offers only these
            # None when that agent is not open to the user: the form then starts on no agent, and the user picks one.
            "picked_name": start_name if any(agent.name == start_name for agent in open_agents) else None,
            # The models a dictation can use now. With none the form has no microphone.
            "speech_models": api.list_speech_models(current_user),
            # By command: what the agent tells, and the hint of the form while its text starts with the command.
            "commands": {
                SideChatCommand.ASK: (
                    "The answer to any question, apart from the chat",
                    "Write your question. Neither it nor the answer gets into the chat.",
                ),
                SideChatCommand.SUMMARY: ("What the chat is about", "Add what the agent must look at, or just press Run."),
                SideChatCommand.WRAPUP: (
                    "What to save and clean up before you finish the chat",
                    "Add what the agent must look at, or just press Run.",
                ),
            },
        }

    def new_chat_page(request: Request, project_dirname: str, project_chat: bool) -> HTMLResponse:
        """The page of a chat not stored yet: a new chat, or the project chat with *project_chat*. The form alone."""
        current_user = request.state.user
        agents = api.list_project_agents(current_user, project_dirname)
        context = {
            **project_frame(api, request, project_dirname),
            **form_parts(current_user, project_dirname, agents, None),
            # By agent name: what the agent writes with in a new chat, and the models the page offers for it.
            "model_settings": {
                agent.name: api.get_new_chat_model_setting(current_user, project_dirname, agent.name) for agent in agents
            },
            "project_chat": project_chat,
        }
        return templates.TemplateResponse(request, "chat/new.html", context)

    # `:int` keeps `new` out: that address is the page of a new chat.
    @router.get("/projects/{project_dirname}/chats/{chat_number:int}", response_class=HTMLResponse)
    def chat_page(request: Request, project_dirname: str, chat_number: int) -> HTMLResponse:
        """One chat: its messages and proposals, and the form that writes one. The chat is read from then on.

        The project chat before its first message has the page of a new chat.
        """
        current_user = request.state.user
        chat_key = ChatKey(project_dirname, chat_number)
        try:
            chat = api.get_chat(current_user, chat_key)
        except NotFoundError:
            if not chat_key.is_project_chat:
                raise
            return new_chat_page(request, project_dirname, project_chat=True)
        api.mark_chat_read(current_user, chat_key)  # before the chats pane is read, so it shows this chat as read
        messages = api.list_messages(current_user, chat_key)
        agents = api.list_project_agents(current_user, project_dirname)
        last_agent_name = next((message.agent_name for message in reversed(messages) if isinstance(message, Answer)), None)
        context = {
            **project_frame(api, request, project_dirname),
            **message_list(current_user, chat, messages),
            **form_parts(current_user, project_dirname, agents, last_agent_name),
            # By agent name: what the agent writes with in this chat, and the models the page offers for it.
            "model_settings": {agent.name: api.get_chat_model_setting(current_user, chat_key, agent.name) for agent in agents},
            "project_chat": chat_key.is_project_chat,
            "side_chats": api.list_side_chats(current_user, chat_key),
        }
        return templates.TemplateResponse(request, "chat/chat.html", context)

    @router.get("/projects/{project_dirname}/chats/new", response_class=HTMLResponse)
    def chat_new_page(request: Request, project_dirname: str) -> HTMLResponse:
        """The page of a new chat of the project: the form alone. It makes no chat: the first message or proposal does."""
        return new_chat_page(request, project_dirname, project_chat=False)

    @router.post("/projects/{project_dirname}/chats/new/messages")
    def chat_create_with_message(request: Request, project_dirname: str, form: Form, upload: FormUpload) -> Response:
        """Create a chat with the user's message to an agent as its first, with the files added to it, and open the chat.

        The lists of models of the page post their picks, as `_model_settings` reads them.
        """
        agent_name = form.get("agent_name")
        if agent_name is None:
            raise HTTPException(status_code=400, detail="pick an agent")
        text = form.get("text", "").replace("\r\n", "\n")  # a browser posts the line breaks of a textarea as CRLF
        model_settings = _model_settings(form)
        chat_key = api.create_chat_with_message(request.state.user, project_dirname, agent_name, text, upload, model_settings)
        # htmx posted the form: it opens the chat
        return Response(headers={"HX-Redirect": f"/projects/{project_dirname}/chats/{chat_key.chat_number}"})

    @router.post("/projects/{project_dirname}/chats/0/first-message")
    def project_chat_create(request: Request, project_dirname: str, form: Form, upload: FormUpload) -> Response:
        """Store the project chat with the user's message to an agent as its first, and show the chat anew.

        The lists of models of the page post their picks, as `_model_settings` reads them.
        """
        agent_name = form.get("agent_name")
        if agent_name is None:
            raise HTTPException(status_code=400, detail="pick an agent")
        text = form.get("text", "").replace("\r\n", "\n")  # a browser posts the line breaks of a textarea as CRLF
        model_settings = _model_settings(form)
        api.create_project_chat_with_message(request.state.user, project_dirname, agent_name, text, upload, model_settings)
        # htmx posted the form: the page of the stored chat comes in place of the page of a new one
        return Response(headers={"HX-Redirect": f"/projects/{project_dirname}/chats/0"})

    @router.post("/projects/{project_dirname}/chats/new/proposals")
    def chat_create_with_proposal(request: Request, project_dirname: str, form: Form, upload: FormUpload) -> Response:
        """Create a chat with the user's proposal in it, with its files, and open the chat."""
        text = form.get("text", "").replace("\r\n", "\n")  # a browser posts the line breaks of a textarea as CRLF
        chat_key = api.create_chat_with_proposal(request.state.user, project_dirname, text, upload)
        # htmx posted the form: it opens the chat
        return Response(headers={"HX-Redirect": f"/projects/{project_dirname}/chats/{chat_key.chat_number}"})

    @router.get("/projects/{project_dirname}/chats/{chat_number:int}/messages/{message_number:int}", response_class=HTMLResponse)
    def message_part(
        request: Request, project_dirname: str, chat_number: int, message_number: int, untitled: bool = False
    ) -> HTMLResponse:
        """One message as the chat page shows it; an answer an agent still writes fetches it every second.

        `untitled` says the chat had no title when the page last drew the answer. The fetch of an answer that ended
        marks the chat read.
        """
        current_user = request.state.user
        message_key = MessageKey(project_dirname, chat_number, message_number)
        message = api.get_message(current_user, message_key)
        chat = api.get_chat(current_user, message_key.chat_key)
        # The answer a message of the user was added to, when it was added to one.
        added_to = None
        if isinstance(message, UserMessage) and message.added_to_message_number is not None:
            added_to = api.get_message(current_user, replace(message_key, message_number=message.added_to_message_number))
        context = {
            "message": message,
            "chat": chat,
            **answer_parts(current_user, chat, [message] if isinstance(message, Answer) else []),
            "writers": {added_to.message_number: added_to.agent_name} if isinstance(added_to, Answer) else {},
        }
        # An answer that ended: this is the last fetch of it. Its agent may have changed files. The page that fetches
        # it shows it, so the chat is read, and the chats pane drops the mark it has for the chat.
        ended = isinstance(message, Answer) and message.status != AnswerStatus.WRITING
        if ended:
            api.mark_chat_read(current_user, chat.key)
        # The agent named the chat since the last fetch. The answer drawn now no longer says `untitled`.
        named = untitled and bool(chat.title)
        panes = [pane for pane, changed in (("files", ended), ("chats", ended or named)) if changed]
        return templates.TemplateResponse(request, "chat/message.html", context, headers=refresh_panes(*panes))

    @router.post(
        "/projects/{project_dirname}/chats/{chat_number:int}/messages/{message_number:int}/stop", response_class=HTMLResponse
    )
    def message_stop(request: Request, project_dirname: str, chat_number: int, message_number: int) -> HTMLResponse:
        """Stop the agent that writes the answer, and give the answer as it is now: still `writing` until the agent is gone."""
        api.stop_answer(request.state.user, MessageKey(project_dirname, chat_number, message_number))
        return message_part(request, project_dirname, chat_number, message_number)

    @router.post("/projects/{project_dirname}/chats/{chat_number:int}/messages", response_class=HTMLResponse)
    def message_send(request: Request, project_dirname: str, chat_number: int, form: Form, upload: FormUpload) -> HTMLResponse:
        """Send the user's message to an agent, with the files added to it, and give the list of the chat as it is then.

        When the form holds a proposal, that proposal is sent as the message, with the text of the form.
        """
        current_user = request.state.user
        agent_name = form.get("agent_name")
        if agent_name is None:
            raise HTTPException(status_code=400, detail="pick an agent")
        text = form.get("text", "").replace("\r\n", "\n")  # a browser posts the line breaks of a textarea as CRLF
        chat_key = ChatKey(project_dirname, chat_number)
        proposal_number = _held_proposal_number(form)
        if proposal_number is None:
            api.send_message(current_user, chat_key, agent_name, text, upload)
        else:
            proposal_key = ProposalKey(project_dirname, chat_number, proposal_number)
            api.send_proposal(current_user, proposal_key, agent_name, text, upload)
        return message_list_part(request, chat_key)

    @router.post("/projects/{project_dirname}/chats/{chat_number:int}/proposals", response_class=HTMLResponse)
    def proposal_write(request: Request, project_dirname: str, chat_number: int, form: Form, upload: FormUpload) -> HTMLResponse:
        """Add the user's proposal to the chat, with its files, and give the list of the chat as it is then.

        When the form holds a proposal of the user, that proposal gets the text of the form, and nothing else of it changes.
        """
        text = form.get("text", "").replace("\r\n", "\n")  # a browser posts the line breaks of a textarea as CRLF
        chat_key = ChatKey(project_dirname, chat_number)
        proposal_number = _held_proposal_number(form)
        if proposal_number is None:
            api.create_proposal(request.state.user, chat_key, text, upload)
        else:
            api.update_proposal(request.state.user, ProposalKey(project_dirname, chat_number, proposal_number), text)
        return message_list_part(request, chat_key)

    @router.post("/projects/{project_dirname}/chats/{chat_number:int}/proposals/{proposal_number:int}/delete")
    def proposal_delete(request: Request, project_dirname: str, chat_number: int, proposal_number: int) -> Response:
        """Delete a proposal, as its author does, or decline it; the page drops it, and fetches the marks of the chats again."""
        api.delete_proposal(request.state.user, ProposalKey(project_dirname, chat_number, proposal_number))
        return Response(headers=refresh_panes("chats"))

    @router.post("/projects/{project_dirname}/chats/{chat_number:int}/agents/{agent_name}/model", response_class=HTMLResponse)
    def model_set(request: Request, project_dirname: str, chat_number: int, agent_name: str, form: Form) -> HTMLResponse:
        """Set what an agent writes with in the chat, and give the lists of every agent as they are then.

        The empty `model` leaves it to the default.
        """
        chat_key = ChatKey(project_dirname, chat_number)
        api.set_chat_model_setting(request.state.user, chat_key, agent_name, form.get("model"), form.get("effort"))
        return templates.TemplateResponse(request, "chat/models.html", _model_lists(api, request.state.user, chat_key))

    return router


def _model_settings(form: dict[str, str]) -> dict[str, tuple[str, str | None]]:
    """The picks of the lists of models on the page of a new chat: the model and the effort, by agent name.

    The lists post `model-<agent name>` and `effort-<agent name>` for each agent. The default posts no model.
    """
    model_settings: dict[str, tuple[str, str | None]] = {}
    for name, model in form.items():
        if name.startswith("model-"):
            agent_name = name.removeprefix("model-")
            model_settings[agent_name] = (model, form.get(f"effort-{agent_name}"))
    return model_settings


def _held_proposal_number(form: dict[str, str]) -> int | None:
    """The number of the proposal the posted form holds, from its field `proposal_number`; None for a form that holds none."""
    proposal_number = form.get("proposal_number")
    if proposal_number is None:
        return None
    if not proposal_number.isdecimal():
        raise HTTPException(status_code=400, detail="no such proposal")
    return int(proposal_number)


def _model_lists(api: Api, current_user: User, chat_key: ChatKey) -> dict[str, object]:
    """What `chat/models.html` shows: the chat, the agents of its project, and what each writes with in the chat."""
    chat = api.get_chat(current_user, chat_key)
    agents = api.list_project_agents(current_user, chat_key.project_dirname)
    model_settings = {agent.name: api.get_chat_model_setting(current_user, chat_key, agent.name) for agent in agents}
    return {"chat": chat, "agents": agents, "model_settings": model_settings}
