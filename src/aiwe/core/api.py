"""Reference file: the contract of every operation, for a web route or any other client that acts for a user."""

from collections.abc import Collection
from dataclasses import replace
from pathlib import Path
from typing import BinaryIO

from aiwe.core.core import Core
from aiwe.core.db.models import (
    AccessLevel,
    Agent,
    Answer,
    Chat,
    ChatKey,
    Message,
    MessageKey,
    Project,
    Proposal,
    ProposalKey,
    User,
    UserMessage,
)
from aiwe.core.errors import ForbiddenError, InvalidOperationError, NotFoundError, UnauthorizedError
from aiwe.core.features.agent.contract import AgentCheck, AgentStep, CliUpdate, ModelSetting
from aiwe.core.features.agent.service import ModelsReload
from aiwe.core.features.agent.software import Software
from aiwe.core.features.chat.service import ChatMark
from aiwe.core.features.dictation.state import DictationState
from aiwe.core.features.file.folder import File, FileEntry
from aiwe.core.features.project.service import ProjectOverview


class Api:
    """The checked door into Core. Core trusts its caller; Api checks who acts, by the rule stated on each method.

    The rules live here and nowhere else: a client never calls Core for a user.

    - "Anyone may call" means no session is needed. "Any user may call" means the client must hold a `User` from
      `authenticate`.
    - A project is open to the users on its access list, each at a level: `read`, `propose` or `full`. The user who
      creates it gets `full`. A method marked "read access" needs any level; one marked "propose access" needs
      `propose` or `full`; one marked "full access" needs `full`. A user below the level gets a ForbiddenError. To a
      user with no access, the admin included, the project is a NotFoundError, as if no project had that dirname. A
      chat, a message and a proposal take the access of their project, and are a NotFoundError or a ForbiddenError
      in the same way.
    - An agent is open to the users the admin names, through `set_agent_access`: only they write to it. A new agent
      is open to no user, and a new user to no agent; the admin is a user like any other here. A method that starts
      an agent for a user says so: it is a ForbiddenError when the agent is not open to that user. Reading is not
      checked: a user sees every answer in a project they have access to, whoever the agent is open to.
    - The app has one admin: the first user, made by `create_first_admin`. Nobody else becomes one, and the admin
      cannot be deleted. Only the admin may call the methods marked "admin only": they manage the users and the
      agents, and show the software of the server and the state of dictation.
    - Errors: UnauthorizedError from `authenticate` alone; ForbiddenError when the user may not act; NotFoundError
      for a name that names nothing; InvalidOperationError when the operation would break a rule of the model,
      listed per method. The web app maps them to a redirect to the sign-in page (401 for a fetch by htmx), 403, 404 and 400.
    """

    def __init__(self, core: Core) -> None:
        self._core = core

    # --- Session ---

    def has_users(self) -> bool:
        """Whether the first admin exists yet; until then the app offers only `create_first_admin`. Anyone may call."""
        return self._core.services.user.has_users()

    def create_first_admin(self, username: str, password: str) -> None:
        """Create the first user, the admin, in an app with no users. Anyone may call.

        The one way to make a user without a session, and the one way to make an admin; open only until it is used
        once. It also makes the system project, with the dirname `system` and `full` for the admin: a project like any
        other, whose `RULES.md` holds the rules of the server. The app puts them into `AGENTS.md` of every project,
        and an agent there is told it may change files outside the folder. A server whose admin was made before the
        app had such a project gets it at the next start. InvalidOperationError once any user exists, for a username
        not of lowercase letters, digits and dashes, or for an empty password.
        """
        self._core.services.user.create_first_admin(username, password)

    def login(self, username: str, password: str) -> str:
        """Open a user session for 30 days and return its token, to pass to `authenticate`. Anyone may call.

        A wrong username or password is an InvalidOperationError, the same for both. After 5 wrong passwords in a row
        the username waits a minute, the right password included; a restart of the app forgets the count. Deletes
        the sessions of every user that ran out.
        """
        return self._core.services.user.login(username, password)

    def logout(self, session_token: str) -> None:
        """End the user session that holds *session_token*. Anyone may call. An unknown token is a no-op."""
        self._core.services.user.logout(session_token)

    def authenticate(self, session_token: str) -> User:
        """The user of the user session that holds *session_token*. Anyone may call.

        UnauthorizedError when there is none or it ran out.
        """
        user = self._core.services.user.find_session_user(session_token)
        if user is None:
            raise UnauthorizedError("sign in first")
        return user

    # --- Users ---
    # A username is lowercase letters, digits and dashes, and names the user in every method here.

    def change_password(self, current_user: User, current_password: str, password: str) -> None:
        """Set the user's own password and end every session of theirs, the caller's included. Any user may call.

        A client that keeps the user signed in calls `login` with the new password next. InvalidOperationError for a
        wrong current password or an empty new one.
        """
        self._core.services.user.change_password(current_user.username, current_password, password)

    def list_users(self, current_user: User) -> list[User]:
        """Every user, by username. Admin only."""
        self._ensure_admin(current_user)
        return self._core.services.user.list_users()

    def create_user(self, current_user: User, username: str, password: str, can_create_projects: bool) -> None:
        """Add user *username*, not an admin. Admin only.

        A user added with *can_create_projects* false creates no project: they work only in the projects other users
        open to them, such as a login for a shared tablet. InvalidOperationError for a taken username, one not of
        lowercase letters, digits and dashes, or an empty password.
        """
        self._ensure_admin(current_user)
        self._core.services.user.create_user(username, password, can_create_projects)

    def set_can_create_projects(self, current_user: User, username: str, value: bool) -> None:
        """Say whether user *username* may create projects. Admin only.

        The projects the user has access to stay as they are, the ones they created too. An unknown user is a
        NotFoundError.
        """
        self._ensure_admin(current_user)
        self._core.services.user.set_can_create_projects(username, value)

    def set_user_password(self, current_user: User, username: str, password: str) -> None:
        """Set the password of user *username* without knowing the old one, and end every session of theirs. Admin only.

        The admin who sets their own is signed out everywhere, this session included. An unknown user is a
        NotFoundError; an empty password an InvalidOperationError.
        """
        self._ensure_admin(current_user)
        self._core.services.user.set_password(username, password)

    def delete_user(self, current_user: User, username: str) -> None:
        """Delete user *username*, end every session of theirs, and take them off the access list of every project. Admin only.

        Every agent is closed to them, and the proposals they wrote are deleted. The messages they wrote stay in
        their chats, and no longer keep who wrote them: an agent that still answers one asks no other agent, as `ask`
        says.

        An unknown user is a NotFoundError. The admin's own username is an InvalidOperationError, and so is a user
        who alone has `full` in a project: nobody could open that project to anyone after. Give another user `full`
        there first.
        """
        self._ensure_admin(current_user)
        if username == current_user.username:
            raise InvalidOperationError("the admin cannot be deleted")
        self._core.services.user.delete_user(username)

    # --- Projects ---
    # A dirname is 1 to 64 lowercase letters, digits and dashes, and names the project in every method here.

    def create_project(self, current_user: User, project_dirname: str, title: str) -> None:
        """Create a project with a folder for its files, and give *current_user* `full` in it. Any user who may create projects.

        *project_dirname* names the folder and the URL until `set_project_dirname` gives the project another; it is unique
        among the projects of all users.
        *title* is what people see: any text, not unique, with the spaces around it dropped. The folder starts as a git
        repository with one commit, `New project`, that holds `README.md` with the title, an empty `RULES.md` for the
        rules of the project, and `.gitignore`; `AGENTS.md`, the app's rules for agents with the rules of the server,
        is there too, outside the history.
        The dirname `system` is taken from the first: the app's own project has it. ForbiddenError for a user the
        admin lets create no project. InvalidOperationError for a dirname not of 1 to 64 lowercase letters, digits and
        dashes, a taken dirname, a folder of that name already in the data dir's `projects/`, or an empty title.
        """
        if not current_user.can_create_projects:
            raise ForbiddenError("you may not create projects")
        self._core.services.project.create_project(current_user.username, project_dirname, title)

    def list_projects(self, current_user: User) -> list[ProjectOverview]:
        """The projects *current_user* has access to, at any level, each as a list of projects shows it. Any user may call.

        `last_chats` of a project are its chats outside the trash where something happened last, three at most, as
        `list_chats` orders them. The project where something happened last comes first: `active_at` of a project is
        that of the first of its `last_chats`. A project with no such chat has none, and stands by the time it was
        created. `marks` holds the mark of each chat of the project that has one, by chat number, as `list_chat_marks`
        gives them. `level` is the level of *current_user* there, so a client shows where they only read or only
        propose. `shared_with` names the other users the project is open to, by username, sorted. It is empty for
        a user below `full`: only `full` sees the access list, as in `list_project_access`. `description` is what
        `README.md` of the project says the project is: the first paragraph after its title, on one line, read from
        the disk at every call. It is None when the file is missing, and when what follows the title starts with no
        letter or digit, such as a list. It is whatever an agent wrote: a client shows it as plain text.
        """
        overviews = self._core.services.project.list_projects(current_user.username)
        return [overview if overview.level == AccessLevel.FULL else replace(overview, shared_with=[]) for overview in overviews]

    def get_project(self, current_user: User, project_dirname: str) -> Project:
        """Project *project_dirname*. Read access. NotFoundError for a dirname no project has."""
        self._ensure_access(current_user, project_dirname, AccessLevel.READ)
        return self._core.services.project.get_project(project_dirname)

    def set_project_title(self, current_user: User, project_dirname: str, title: str) -> None:
        """Give project *project_dirname* the title *title*. Full access.

        *title* is what people see: any text, not unique, with the spaces around it dropped. It may change at any
        time, also while an agent writes in the project: nothing but the pages of the app shows it. `README.md` of the
        project keeps the heading it has. NotFoundError for a dirname no project has; InvalidOperationError for an empty
        title.
        """
        self._ensure_access(current_user, project_dirname, AccessLevel.FULL)
        self._core.services.project.set_title(project_dirname, title)

    def set_project_dirname(self, current_user: User, project_dirname: str, new_dirname: str) -> None:
        """Give project *project_dirname* the dirname *new_dirname*, and rename its folder to it. Full access.

        From then on *new_dirname* names the project in every method here and in its URL, and *project_dirname* names none:
        it is free for another project at once, so an old link to a page, a chat or a file of the project leads
        nowhere, or to the project that took the dirname since. The chats keep their numbers, so a link
        `chats/<chat_number>` written in the project still leads to its chat, and a chat that was unread stays so.
        The files, their history and the chats move with the folder, and an agent goes on in the session it has in a
        chat. The dirname the project already has changes nothing. The dirname of the system project never changes: the app
        finds that project by it. NotFoundError for a dirname no project has. InvalidOperationError for a dirname not of 1
        to 64 lowercase letters, digits and dashes, a taken dirname, a folder of that name already in the data dir's
        `projects/`, the system project, or while an agent writes in the project: its CLI works in the folder.
        """
        self._ensure_access(current_user, project_dirname, AccessLevel.FULL)
        self._core.services.project.set_dirname(project_dirname, new_dirname)

    def get_project_access(self, current_user: User, project_dirname: str) -> AccessLevel:
        """The level of *current_user* in project *project_dirname*, so a client offers only what they may do. Read access.

        NotFoundError for a dirname no project has.
        """
        return self._ensure_access(current_user, project_dirname, AccessLevel.READ)

    def list_project_access(self, current_user: User, project_dirname: str) -> dict[str, AccessLevel | None]:
        """Every user of the app, by username, with their level in project *project_dirname*. Full access.

        None for a user with no access to the project. The caller is among them. NotFoundError for a dirname no project
        has.
        """
        self._ensure_access(current_user, project_dirname, AccessLevel.FULL)
        return self._core.services.project.list_access(project_dirname)

    def set_project_access(self, current_user: User, project_dirname: str, username: str, level: str | None) -> None:
        """Give user *username* the level *level* in project *project_dirname*; None takes their access away. Full access.

        *level* is `read`, `propose` or `full`. A user with `read` sees the chats, the files and the proposals of the
        project. One with `propose` also creates chats, names a chat that has no title, writes proposals, and changes
        and deletes their own: the level for a user who writes to no agent and asks through another user. One with
        `full` writes to the agents open to them, sends and declines proposals, stops agents, renames and trashes
        chats, sets models, deletes files, and changes this list; they create chats too, and write no proposal. A
        proposal a user wrote stays when their level changes. The change holds from the user's next request. Nobody
        changes their own level, so a project always keeps a user with `full`. NotFoundError for a dirname no project
        has, or an unknown user; InvalidOperationError for the caller's own username, or any other level.
        """
        self._ensure_access(current_user, project_dirname, AccessLevel.FULL)
        if username == current_user.username:
            raise InvalidOperationError("you cannot change your own access")
        self._core.services.project.set_access(project_dirname, username, level)

    # --- Files ---
    # A file is named by its path from the project folder, with `/` between the parts, such as `recipes/menu.md`.
    # Every method here takes the dirname of the project. The files are read from the disk at every call, so a change an
    # agent made shows at once. A `.git` folder is never listed or read. `.aiwe`, the app's own place in the folder, is
    # read like any other folder: the chats as text, the files users sent, and the drafts and working files of agents.

    def list_files(
        self, current_user: User, project_dirname: str, open_paths: Collection[str] = (), all_files: bool = False
    ) -> list[FileEntry]:
        """The files and folders of project *project_dirname*, as a tree. Read access.

        Without *all_files* the tree is the main view, made for a person. `README.md` and `RULES.md` of the project
        come first, then its folders, then its files, both by name, then `uploads` and `drafts` of `.aiwe`. Each of
        those four has `special` set, so a client marks it. The view leaves out `AGENTS.md` of the project, every name
        that starts with a dot, and every folder that holds nothing but such names. A file it leaves out is still read
        by `get_file`.

        With *all_files* the tree is the folder as it is on the disk: its folders first, then its files, both by name,
        and `.aiwe` last, whole. No entry has `special` set.

        A folder comes with its own entries, in the same order, only when *open_paths* names it and every folder above
        it in the tree, each by its path from the project folder: a client names the folders its user opened, so a
        folder with thousands of files is read only then. A path that names no folder is passed over. A folder that
        is a symlink comes without entries, and a symlink that leads nowhere is left out. The tree is empty when the
        folder of the project is gone from the disk. NotFoundError for a dirname no project has.
        """
        self._ensure_access(current_user, project_dirname, AccessLevel.READ)
        return self._core.services.file.list_files(project_dirname, open_paths, all_files)

    def get_file(self, current_user: User, project_dirname: str, path: str) -> File:
        """The file *path* of project *project_dirname*: how to show it, its size, and its text when shown as text. Read access.

        The end of the name gives the kind: `.md` is `markdown`; `.png`, `.jpg`, `.jpeg`, `.gif`, `.webp` and `.svg`
        are `image`; `.pdf` is `pdf`; any other is `text`. Only `markdown` and `text` come with the text. Such a
        file over 2 MB, or one that is not UTF-8, is `binary` and has no text: a client can only hand it over through
        `get_file_path`. The text is whatever an agent wrote: a client that shows it must not let it run as HTML.
        `modified_at` is when the content last changed; for a file of `.aiwe/uploads/` that is when it was sent.
        `deletable` says whether `delete_file` takes the file, whoever asks: a client offers that only to a user with
        full access. NotFoundError for a dirname no project has, and for a path that names no file: nothing is there, it
        is a folder, it is in a `.git` folder, or it leads out of the project folder, by `..` or by a symlink.
        """
        self._ensure_access(current_user, project_dirname, AccessLevel.READ)
        return self._core.services.file.get_file(project_dirname, path)

    def get_file_path(self, current_user: User, project_dirname: str, path: str) -> Path:
        """Where the file *path* of project *project_dirname* is on the disk, for a client that hands over its bytes. Read access.

        The path is absolute, has every `..` and symlink resolved, and is inside the project folder. The file may
        hold anything an agent wrote, a page with scripts included: a client that gives it to a browser must keep it
        from running them. NotFoundError for a dirname no project has, and for a path that names no file: nothing is
        there, it is a folder, it is in a `.git` folder, or it leads out of the project folder, by `..` or by a
        symlink.
        """
        self._ensure_access(current_user, project_dirname, AccessLevel.READ)
        return self._core.services.file.get_file_path(project_dirname, path)

    def delete_file(self, current_user: User, project_dirname: str, path: str) -> None:
        """Delete the file *path* of project *project_dirname* from the disk. Full access.

        For a file the user no longer needs, such as one sent by mistake. Only a file with `deletable` set goes: one
        the main view of `list_files` shows, but `README.md` and `RULES.md`. That is a file of the project, or one of
        `.aiwe/uploads/` or `.aiwe/drafts/`, with no name on its way that starts with a dot. The rest is the app's or
        the agents'. Only a file goes, never a folder, and a folder left empty stays. A path that is a symlink deletes
        the file it leads to.

        A file of the project stays in the history as the last commit took it, and the next commit records that it is
        gone; what no commit took is lost, such as a file git ignores or a change made since. A file of `.aiwe` is
        outside the history: it is gone for good. A message or a proposal that named a deleted file keeps the path,
        which then names nothing; `send_proposal` leaves such a file out. Allowed while an agent writes in the
        project: the agent then finds no file there.

        NotFoundError for a dirname no project has, and for a path that names no file, as in `get_file`;
        InvalidOperationError for a file that is not `deletable`.
        """
        self._ensure_access(current_user, project_dirname, AccessLevel.FULL)
        self._core.services.file.delete_file(project_dirname, path)

    # --- Chats ---
    # A chat is in one project and has a number there: 1 for the first chat of the project, then the largest plus
    # one. The number never changes. A method names a chat that exists by *chat_key*: the dirname of its project and that
    # number. No chat is made empty: a chat is made with the first thing written in it, a message or a proposal. A
    # client that offers a new chat shows a form and calls nothing until the user sends it.

    def create_chat_with_message(
        self,
        current_user: User,
        project_dirname: str,
        agent_name: str,
        text: str,
        files: list[tuple[str, BinaryIO]],
        model_settings: dict[str, tuple[str, str | None]],
    ) -> ChatKey:
        """Add a chat to project *project_dirname* with the user's first message. Full access, and the agent open to the user.

        The key of the chat is returned. Agent *agent_name* answers the message. It is sent as `send_message` sends one to a chat
        where no agent writes, and all that method says of *text*, *files* and the answer holds here.

        *model_settings* is what agents write with in the new chat, by agent name: the model and the effort, as
        `set_chat_model_setting` takes them. They are stored as the settings of the chat before the answer starts, so
        the first answer is written with them. An agent with no key writes with the default: what
        `get_new_chat_model_setting` gives as `used`. A key may name any agent, such as one that agent *agent_name*
        will ask.

        The chat starts with no title: its `title` is empty, and its `shown_title` stands in for it. The agent that
        answers gives it one, through `title_chat`, and a user may through `set_chat_title`.

        The chat, its settings and the message are stored together. A call that is refused leaves no chat and uses no
        chat number; a file saved before the refusal stays in the uploads.

        NotFoundError for a dirname no project has, or a name no agent has, a key of *model_settings* too; ForbiddenError
        also for an agent that is not open to the user; InvalidOperationError for an empty text or one of whitespace
        only, a file whose name has no file name in it or has a control character, a model of *model_settings* its
        agent's CLI does not offer, or an effort that is not a level of its model.
        """
        self._ensure_access(current_user, project_dirname, AccessLevel.FULL)
        self._ensure_open(current_user, agent_name)
        return self._core.services.message.create_chat_with_message(
            project_dirname, current_user.username, agent_name, text, files, model_settings
        )

    def create_chat_with_proposal(
        self, current_user: User, project_dirname: str, text: str, files: list[tuple[str, BinaryIO]]
    ) -> ChatKey:
        """Add a chat to project *project_dirname* with a proposal of *current_user* in it. Only a user with `propose`.

        The key of the chat is returned. How a user who writes to no agent starts a chat. The proposal is as `create_proposal`
        writes one: *text* is stored as given, and *files* are saved in `.aiwe/uploads/` of the project. The chat
        starts with no title and no message, with the mark `proposal`. It stays when the proposal is declined or
        deleted. The chat and the proposal are stored together: a call that is refused leaves no chat; a file saved
        before the refusal stays in the uploads. NotFoundError for a dirname no project has; ForbiddenError for a user
        with `read` or `full`; InvalidOperationError for an empty text or one of whitespace only, or a file whose
        name has no file name in it or has a control character.
        """
        if self._ensure_access(current_user, project_dirname, AccessLevel.PROPOSE) == AccessLevel.FULL:
            raise ForbiddenError("with full access you write to an agent yourself, not a proposal")
        return self._core.services.message.create_chat_with_proposal(project_dirname, current_user.username, text, files)

    def set_chat_title(self, current_user: User, chat_key: ChatKey, title: str) -> None:
        """Give chat *chat_key* the title *title*. Full access, whatever title it has; propose access while it has none.

        *title* is what people see in the list of chats: any text, not unique. It is stored on one line: every run of
        spaces and line breaks becomes one space, and those at the ends are dropped. Allowed while an agent writes in
        the chat. The app writes the text file of the chat again, with the new title in its first line; the commits
        made before keep the old one. Once a chat has a title, no agent changes it. NotFoundError for a key no chat
        has; ForbiddenError also for a user with `propose` when the chat has a title; InvalidOperationError for an
        empty title.
        """
        level = self._ensure_access(current_user, chat_key, AccessLevel.PROPOSE)
        if level != AccessLevel.FULL and self._core.services.chat.get_chat(chat_key).title:
            raise ForbiddenError("the chat has a title: only a user with full access changes it")
        self._core.services.chat.set_chat_title(chat_key, title)

    def trash_chat(self, current_user: User, chat_key: ChatKey) -> None:
        """Put chat *chat_key* in the trash: out of the way, and closed until `restore_chat` takes it back. Full access.

        For a chat nobody needs, such as a test or one that went wrong. Its `in_trash` is then true, and a client
        lists it apart from the other chats. Nothing of it is deleted: its messages and its proposals are read as
        before. `send_message` refuses it, and so does every method that writes, changes, sends or deletes a proposal.
        The app moves its text file from `.aiwe/chats/` to `.aiwe/trash/chats/<chat_number>.txt` of the
        project folder, and keeps it up to date there. The search of an agent skips that folder, so agents no longer
        find the chat when they search the others; one may still read the file by its path, and an agent that read
        the chat before still remembers it. The chat loses its mark, and gets none while it is in the trash, with a
        proposal that waits there too. Its folder in `.aiwe/scratch/` and the files sent with its messages stay. A
        chat already in the trash stays there. NotFoundError for a key no chat has; InvalidOperationError while an
        agent writes in the chat: wait for it, or stop it with `stop_answer`.
        """
        self._ensure_access(current_user, chat_key, AccessLevel.FULL)
        self._core.services.chat.trash_chat(chat_key)

    def restore_chat(self, current_user: User, chat_key: ChatKey) -> None:
        """Take chat *chat_key* out of the trash: it is a chat like any other again. Full access.

        Its `in_trash` is then false, `send_message` takes it, and the app moves its text file back to
        `.aiwe/chats/`, where agents find it. Each agent still has the session it had there. A chat that is not in
        the trash stays as it is. NotFoundError for a key no chat has.
        """
        self._ensure_access(current_user, chat_key, AccessLevel.FULL)
        self._core.services.chat.restore_chat(chat_key)

    def title_chat(self, answer_token: str, title: str) -> None:
        """Give the chat of the agent that holds *answer_token* its first title, *title*. No user acts: the token is the check.

        For `aiwe title` in the shell of an agent. *answer_token* is the one `ask` takes: `AIWE_TOKEN` of a run that
        writes an answer to the user, good until the agent is gone or is being stopped. An agent that starts an answer
        to the user in a chat with no title is told so. It titles a chat once: after that only the user changes the
        title, through `set_chat_title`. *title* is stored as `set_chat_title` stores it. The text file of the
        chat gets the title when the answer of the agent ends. InvalidOperationError for a token no agent that may
        still act holds, an empty title, or a chat that has a title.
        """
        self._core.services.message.title_chat(answer_token, title)

    def list_chats(self, current_user: User, project_dirname: str) -> list[Chat]:
        """The chats of project *project_dirname*, the one where something happened last first. Read access.

        What happens in a chat: a message is sent there, an answer ends, an answer to a question of an agent too, or
        a proposal is written. A proposal counts only while it waits: a chat goes back down when its last one is
        declined. A chat with none of these stands by the time it was created. `active_at` of a chat is that time. The chats in
        the trash are among them, each with `in_trash` true: a client lists them apart. NotFoundError for a dirname no
        project has.
        """
        self._ensure_access(current_user, project_dirname, AccessLevel.READ)
        return self._core.services.chat.list_chats(project_dirname)

    def list_chat_marks(self, current_user: User, project_dirname: str) -> dict[int, ChatMark]:
        """The mark of each chat of project *project_dirname* that has one, by chat number, for a list of the chats. Read access.

        `working`: an agent writes an answer in the chat now. `proposal`: a proposal waits there, and the chat is not
        in the trash. `new`: an answer to the user ended there, and `mark_chat_read` has not cleared the chat since.
        `failed`: the same, and the answer that ended last there failed or was stopped. A chat has the first of the
        four that holds, in this order: one where an agent writes is `working`, whatever else is there. A chat with
        none of these is not in the result. The mark is the chat's, the same for every user. `mark_chat_read` does
        not clear `proposal`: it goes when the last proposal of the chat is sent or deleted. The app keeps the chats
        to mark `new` or `failed` in memory: after a restart no chat has such a mark, the chats whose answers the
        restart cut included. NotFoundError for a dirname no project has.
        """
        self._ensure_access(current_user, project_dirname, AccessLevel.READ)
        return self._core.services.chat.list_marks(project_dirname)

    def mark_chat_read(self, current_user: User, chat_key: ChatKey) -> None:
        """Record that the user saw the answers of chat *chat_key*. Read access, but only full access changes anything.

        For a client that shows the chat: it calls this when it shows the chat, and when it shows an answer that has
        just ended. The chat then has no `new` or `failed` mark in `list_chat_marks`, for every user, until another
        answer to the user ends there. For a user with `read` or `propose` the call does nothing. NotFoundError for a
        key no chat has.
        """
        level = self._ensure_access(current_user, chat_key, AccessLevel.READ)
        self._core.services.chat.get_chat(chat_key)  # NotFoundError for a key no chat has
        if level == AccessLevel.FULL:
            self._core.services.chat.mark_read(chat_key)

    def get_chat(self, current_user: User, chat_key: ChatKey) -> Chat:
        """Chat *chat_key*. Read access. NotFoundError for a key no chat has."""
        self._ensure_access(current_user, chat_key, AccessLevel.READ)
        return self._core.services.chat.get_chat(chat_key)

    # --- Messages ---
    # A message is one text in a chat and has a number there: 1 for the first message of the chat, then the largest
    # plus one, whatever the kind. The number never changes, and the numbers give the order in the chat. It is of one
    # of two kinds, each a class: `UserMessage`, what the user wrote to an agent; `Answer`, what an agent wrote back,
    # to the user or to an agent that asked it. An answer to an agent holds the question in `question`. A method
    # names a message that exists by *message_key*: the key of its chat and that number. A message names another
    # message of its chat by the number alone.

    def send_message(
        self, current_user: User, chat_key: ChatKey, agent_name: str, text: str, files: list[tuple[str, BinaryIO]]
    ) -> None:
        """Add the user's message to chat *chat_key*; agent *agent_name* answers it. Full access, and the agent open to the user.

        A message added to an answer that is being written is checked the same way. An agent closed to the user
        meanwhile still ends the answer it writes for them.

        *files* are the files sent with the message, each as its name and its open file, which is read from where it
        stands to its end and left open. Each is saved as a new file in `.aiwe/uploads/` of the project of the chat,
        under the last part of its name: a name with folders in it, as some browsers send, loses them. A file there is
        never overwritten: when the name is taken, `-2`, `-3` and so on come before its suffix. The uploads are outside
        the history of the project, and the app deletes one only through `delete_file`. The size has no limit. The
        message keeps the paths of its files from the project folder, such as `.aiwe/uploads/scan.pdf`, in
        `attachments`, and the agent gets them as a list after the text, so it can read the files. An agent that
        missed the message gets the list too, with the message. The agent may move a file into the project: the
        message still names the old path. A message refused once a file is saved leaves it in the uploads: for a
        later file with a bad name, or an agent that takes no message now. Sending it again saves the files once more.

        An agent that still writes an answer to the user in this chat starts no second one. It gets the message while
        it works, at its next step, and the answer it writes covers this message too. The message then names that
        answer in
        `added_to_message_number`. A message that comes when the agent has no step left
        is answered right after, in the same answer: the answer then fails if the agent fails on either. If that
        answer fails, the agent may not have read the message: it gets it again with the next message sent to it in
        the chat. For a moment such a message is refused: while
        the agent is being stopped, and once it gave its answer; send it again then. The rest is about a message to
        an agent that does not write in the chat.

        *text* is stored as given. The message keeps *current_user* as the user who wrote it: the agent may ask only
        the agents open to that user, as `ask` says. No method gives that user back. The answer comes right after
        the user's message: `writing` at first,
        then `done` with the text, or `failed` with the reason and the part of the answer the agent finished, if any.
        The call does not wait for it: read the messages again to follow it. The agent works in the project folder
        and may change its files. The commands it runs, and those of the agents it asks, get the folder
        `.aiwe/scratch/<chat_number>/` of the project folder as their temp folder: the app makes it and never cleans it.
        The app also makes `.aiwe/drafts/`, where agents put the files the user may look at before they are worth
        keeping. It remembers its earlier work in the chat. With the message it gets what others
        wrote there since. If its last answer in the chat did not finish, it is told why, unless its CLI never
        started or the app itself was killed meanwhile. While it writes, the agent may ask other agents, through
        `ask`, and title a chat that has none, through `title_chat`. The agent writes with the model and the effort
        set for it in the chat when the message is sent: what `get_chat_model_setting` gives as `used`. The answer
        keeps both, and a setting changed later does not reach it. They may differ from answer to answer: the agent
        still remembers the chat. An agent whose CLI gave no list of models is given neither: its CLI chooses, and
        with it what that CLI does in a chat it already wrote in: it may keep the model of its last message or go
        back to its own. The
        agent runs with its login and the right to do anything the server's account may. A `claude-cli` agent gets
        none of the settings of that account; a `codex-cli` agent gets the settings of its home folder, which are
        those of that account when it has no folder of its own. An agent that writes when the app stops
        fails, and is not started again.

        The app commits the project folder around the answer. Before the agent starts it commits what changed
        outside any message, such as a file the user edited by hand, as `Changes outside a chat`. If git fails then,
        the agent does not start, and the answer is `failed` with git's reason. When the answer is final, a failed or
        stopped one too, the app commits all that changed meanwhile, by the agents it asked too: the subject is the
        first line of *text*, cut to 72 characters, and the body names the chat, the agent and the answer. No change
        makes no commit. Either commit may hold what another agent wrote at the same time. The answer keeps the files
        of the second commit as `changed_files`: new, changed and deleted, a moved file as a deleted one and a new
        one. A file that a commit for another answer took first is not among them. If git fails then, the answer
        stays as it is with no such files, and the next commit takes the changes.

        Before the agent starts, the app writes `AGENTS.md` of the project again when its text is not current: the
        rules of the server in it are `RULES.md` of the system project as it is then, and the rules of the project
        are its own `RULES.md`.

        When the message is stored, and again when the answer is final, the app writes the whole chat as text to
        `.aiwe/chats/<chat_number>.txt` of the project folder, over the file that is there: every message with its author
        and whom it is for, the questions of the agents and the answers to them included, without an answer that is
        still written. Agents search these files; no client reads them.

        NotFoundError for a key no chat has, or a name no agent has; ForbiddenError also for an agent that is not open
        to the user;
        InvalidOperationError for an empty text or one of whitespace only, a chat in the trash, which `restore_chat`
        takes back first, a file whose name has no file name in it
        or has a control character, an agent that writes in this chat and takes no more into
        its answer, or an
        agent that answers a question of another agent in this chat: send the message again when it has finished.
        """
        self._ensure_access(current_user, chat_key, AccessLevel.FULL)
        self._ensure_open(current_user, agent_name)
        self._core.services.message.send_message(chat_key, current_user.username, agent_name, text, files)

    def list_messages(self, current_user: User, chat_key: ChatKey) -> list[UserMessage | Answer]:
        """The messages of the user in chat *chat_key* and the answers to them, in the order of the chat. Read access.

        An answer comes right after the user's message it answers, and names it in `reply_to_message_number`. A
        message the user added to an answer while its agent wrote comes later, and names the answer in
        `added_to_message_number`. What the agents asked each other is not here: `list_talk` gives it for each answer.
        NotFoundError for a key no chat has.
        """
        self._ensure_access(current_user, chat_key, AccessLevel.READ)
        return self._core.services.message.list_messages(chat_key)

    def list_talk(self, current_user: User, message_key: MessageKey) -> list[Answer]:
        """The answers to what the agent of answer *message_key* asked other agents while it wrote that answer. Read access.

        They come in the order the questions were asked. Each holds its question in `question` and names the answer
        in `asked_by_message_number`. The agent of *message_key* asked every question; the agent of each answer
        here is the one that was asked. Such an answer is followed like any other: by `get_message` and `list_steps`.
        The list is empty for an answer whose agent asked no one, and for a message that is not an answer to the user.
        NotFoundError for a key no message has.
        """
        self._ensure_access(current_user, message_key, AccessLevel.READ)
        return self._core.services.message.list_talk(message_key)

    def get_message(self, current_user: User, message_key: MessageKey) -> Message:
        """Message *message_key*, of any kind. Read access.

        Read an answer again to follow it: `writing` turns `done` with the text, or `failed` with the reason
        and the part of the answer the agent finished, if any. `list_steps` tells what the agent does meanwhile.
        NotFoundError for a key no message has.
        """
        self._ensure_access(current_user, message_key, AccessLevel.READ)
        return self._core.services.message.get_message(message_key)

    def list_steps(self, current_user: User, message_key: MessageKey) -> list[AgentStep]:
        """What the agent has done so far to write answer *message_key*. Read access.

        For showing the work while it goes on. The steps come in the order the agent took them: each finished piece
        of its text, and each call of a tool with what the call is about, cut to one line, without the path of the
        project folder at its start: the tool's first text argument for a `claude-cli` agent; the command, the
        changed files or the search query for a `codex-cli` agent. Only the last step may have `done` false: what the
        agent is on now, which its next step replaces. That is the text it has written so far; and, for a `claude-cli`
        agent only, a tool call whose arguments it still writes, with an empty text, or the tool `thinking`. A
        `codex-cli` agent gives no step while it thinks or prepares a call. The app keeps them in memory, and only while the
        agent writes: the list is empty for an answer that is `done` or `failed`, and for a message that is not an
        answer. NotFoundError for a key no message has.
        """
        self._ensure_access(current_user, message_key, AccessLevel.READ)
        return self._core.services.message.list_steps(message_key)

    def stop_answer(self, current_user: User, message_key: MessageKey) -> None:
        """Stop the agent that writes answer *message_key*, and the agents it asked that still write. Full access.

        The call does not wait: each agent is asked to end, and killed if it has not within seconds. Its answer is
        `writing` until the agent is gone, then `failed` with the reason `stopped by the user`: read it again to
        follow. Nothing is undone: the files the agents changed stay, and each agent remembers the work it did. With
        its next message in the chat an agent learns that it was stopped, unless the stop came before its CLI
        started. Nothing happens to a message no agent writes now: an answer that is `done` or `failed`, or a
        message that is not an answer. NotFoundError for a key no message has.
        """
        self._ensure_access(current_user, message_key, AccessLevel.FULL)
        self._core.services.message.stop_answer(message_key)

    # --- Proposals ---
    # A proposal is a message a user with `propose` wrote for another user to send: the way to ask an agent for a user
    # who may write to none. It waits in its chat, and every user of the project sees it there. A user with `full` and
    # an open agent sends it as their own message, changed or not, or declines it. Until then its author may change it
    # or delete it; after that it is gone, and nothing tells its author. It is not a message: no agent ever
    # gets it, the text file of the chat does not hold it, and neither does the record of any run. It has a number
    # in its chat: 1 for the first proposal written there, then one more than the last, which is never given again. A
    # method names a proposal that exists by *proposal_key*: the key of its chat and that number. A proposal is sent
    # one at a time, by a user who acts: the app sends none by itself.

    def list_proposals(self, current_user: User, chat_key: ChatKey) -> list[Proposal]:
        """The proposals that wait in chat *chat_key*, the oldest first. Read access.

        Each comes with the name of the user who wrote it. A proposal that was sent or deleted is not among them.
        Those of a chat in the trash are listed too. NotFoundError for a key no chat has.
        """
        self._ensure_access(current_user, chat_key, AccessLevel.READ)
        return self._core.services.message.list_proposals(chat_key)

    def create_proposal(self, current_user: User, chat_key: ChatKey, text: str, files: list[tuple[str, BinaryIO]]) -> None:
        """Add a proposal of *current_user* to chat *chat_key*. Only a user with `propose`.

        A user with `full` writes no proposal: they write to an agent themselves. *text* is stored as given. *files*
        are saved in `.aiwe/uploads/` of the project at once, as `send_message` saves the files of a message, and the
        proposal keeps their paths in `attachments`. The chat then has the mark `proposal`, and stands in `list_chats`
        as one where something has just happened. NotFoundError for a key no chat has; ForbiddenError for a user with
        `read` or `full`; InvalidOperationError for an empty text or one of whitespace only, a chat in the trash, or
        a file whose name has no file name in it or has a control character.
        """
        if self._ensure_access(current_user, chat_key, AccessLevel.PROPOSE) == AccessLevel.FULL:
            raise ForbiddenError("with full access you write to an agent yourself, not a proposal")
        self._core.services.message.create_proposal(chat_key, current_user.username, text, files)

    def update_proposal(self, current_user: User, proposal_key: ProposalKey, text: str) -> None:
        """Give proposal *proposal_key* the text *text*. Only its author, with propose access.

        For an author who saw a mistake. *text* is stored as given. Only the text changes: the files of the proposal
        stay as they are, and none is added. The time it was written stays, so the chat does not move in
        `list_chats`. A proposal that was sent or declined is gone, and its author changes nothing of it.
        NotFoundError for a key no proposal has; ForbiddenError for a proposal of another user, whatever the level of
        the caller; InvalidOperationError for an empty text or one of whitespace only, or a proposal of a chat in the
        trash.
        """
        self._ensure_access(current_user, proposal_key, AccessLevel.PROPOSE)
        if self._core.services.message.get_proposal(proposal_key).username != current_user.username:
            raise ForbiddenError("only its author changes a proposal")
        self._core.services.message.update_proposal(proposal_key, text)

    def delete_proposal(self, current_user: User, proposal_key: ProposalKey) -> None:
        """Delete proposal *proposal_key*. Propose access for its author; full access for a proposal of another user.

        This is also how a user with `full` declines a proposal. The files of the proposal stay in the uploads.
        NotFoundError for a key no proposal has, such as one that was sent or deleted; ForbiddenError for a proposal
        of another user without `full`; InvalidOperationError for a proposal of a chat in the trash.
        """
        self._ensure_access(current_user, proposal_key, AccessLevel.PROPOSE)
        if self._core.services.message.get_proposal(proposal_key).username != current_user.username:
            self._ensure_access(current_user, proposal_key, AccessLevel.FULL)
        self._core.services.message.delete_proposal(proposal_key)

    def send_proposal(
        self, current_user: User, proposal_key: ProposalKey, agent_name: str, text: str, files: list[tuple[str, BinaryIO]]
    ) -> None:
        """Send proposal *proposal_key* to agent *agent_name* as the user's own message. Full access, the agent open to the user.

        The message has the text *text*, and the proposal is deleted. *text* is the text of the proposal as the user
        left it: a client shows it for the user to read and change. The message goes to the chat of the proposal, and
        all that `send_message` says holds for it. It is the message of *current_user*: it keeps no link to the
        proposal, and no agent can tell who proposed. It gets the files of the proposal that are still in the
        uploads, then *files*, which the user added; a file deleted from the uploads since is left out. The message
        is stored and the proposal deleted together: a send that is refused leaves the proposal as it was, and of two
        sends of one proposal one passes and the other is a NotFoundError.

        The errors of `send_message`. NotFoundError also for a key no proposal has.
        """
        self._ensure_access(current_user, proposal_key, AccessLevel.FULL)
        self._ensure_open(current_user, agent_name)
        self._core.services.message.send_proposal(proposal_key, current_user.username, agent_name, text, files)

    # --- Dictation ---
    # A user may say a message in place of typing it. voxo, a speech-to-text service, turns the sound into text. A core
    # built with a `Voxo` reaches voxo at that address, with that token. In any other core voxo is not set, and no
    # dictation can start. The app stores nothing of a dictation, and a dictation belongs to no project and no chat.
    # The methods any user may call take the user and check nothing of them: that the client holds a `User` is the
    # check.

    def get_dictation_state(self, current_user: User) -> DictationState:
        """Whether a dictation can start now, and why not when none can. Admin only.

        The state has the address of voxo the app was given, None while voxo is not set; the speech models a
        dictation can use now; and the `problem`: why no dictation can start, in words for the admin. The problem is
        None when one can start, and then there is at least one model. It tells that voxo is not set, does not answer
        at its address, refuses the app, or has no model downloaded. The token of voxo is not in the state. Each call
        asks voxo, which may take seconds.
        """
        self._ensure_admin(current_user)
        return self._core.services.dictation.get_state()

    def list_speech_models(self, current_user: User) -> list[str]:  # noqa: ARG002 -- holding a user is the check
        """The speech models a dictation can use now, by the name voxo gives each. Any user may call.

        Empty while a dictation cannot start: voxo is not set, does not answer, has no model downloaded, or refuses
        the app. Each call asks voxo, so a model downloaded meanwhile shows at once.
        """
        return self._core.services.dictation.get_state().models

    def get_dictation_script(self, current_user: User) -> bytes:  # noqa: ARG002 -- holding a user is the check
        """The page script of voxo: a JavaScript module, as voxo gives it. Any user may call.

        Its `dictate` takes the sound of the microphone and posts it, piece by piece, to `dictations` beside the
        address the page got the script from; a client passes each such request to `dictate` here.
        InvalidOperationError when voxo is not set or does not answer.
        """
        return self._core.services.dictation.get_script()

    def dictate(self, current_user: User, query: str, sound: bytes) -> bytes:  # noqa: ARG002 -- holding a user is the check
        """Pass a request of the page script to voxo, and return its answer as it is, for the script. Any user may call.

        *query* is the query string of the request and *sound* its body: a piece of the sound of one dictation, with
        a model of `list_speech_models` named in the query. The answer is JSON: the text the piece changed. The first
        piece of a dictation may take seconds, while voxo loads the model. InvalidOperationError, with the reason for
        the user, when voxo is not set, does not answer, or refuses the request, as it does for a model it does not
        have.
        """
        return self._core.services.dictation.dictate(query, sound)

    # --- Model settings ---
    # The model and the effort an agent writes with are set in three scopes: the app, a project, and a
    # chat. An agent that writes in a chat, picked by the user or asked by another agent, takes the setting of the
    # chat, else of its project, else of the app, else the choice of its CLI: the model the CLI names as its own, or
    # the first of its list, at that model's own effort level, else `medium`, else its first. A scope stores only its
    # own setting, never a copy of a wider one: a change of a default holds at once in every chat that sets nothing
    # itself. The settings are of the app, a project or a chat, the same for every user.
    #
    # A `ModelSetting` is one agent in one scope. `models` is what the agent's CLI offers its login, in the order the
    # CLI gave them, each with its effort levels. `name` of a model is its exact name, such as `claude-opus-5-5`, never
    # an alias the CLI moves to a newer model: a setting and an answer keep that name, and `title` is what people read.
    # The app asks a CLI when it starts and when the agent gets a login,
    # and keeps the answer in memory, so a model that came later shows after a restart. The list is empty until the
    # CLI answers, which takes seconds, when the CLI gave none, and for a name no agent has: nothing can be set then,
    # and the CLI chooses. `model` and `effort` are what the scope sets itself, None when it sets nothing.
    # `default_model` and `default_effort` are what holds while it sets nothing, from the wider scopes. `used` gives
    # the pair the agent writes with in the scope. A stored setting that names a model or an effort the CLI no longer
    # offers is passed over in every scope, as if it were not set.
    #
    # Every `set_` method takes *model*, the name of one of `models`, and *effort*, one of that model's levels, or None
    # for a model that has none. None for *model* takes the setting of the scope away, and *effort* is then not used.
    # A change holds from the next answer the agent starts: an answer being written goes on as it started.
    # InvalidOperationError for a model the agent's CLI does not offer, and for an effort that is not a level of the
    # model. NotFoundError for a name no agent has.

    def get_app_model_setting(self, current_user: User, agent_name: str) -> ModelSetting:
        """What agent *agent_name* writes with in the app, where no project and no chat sets it. Admin only.

        Its default is the choice of the agent's CLI.
        """
        self._ensure_admin(current_user)
        return self._core.services.agent.get_model_setting(agent_name)

    def set_app_model_setting(self, current_user: User, agent_name: str, model: str | None, effort: str | None) -> None:
        """Set what agent *agent_name* writes with in every project that sets nothing itself. Admin only."""
        self._ensure_admin(current_user)
        self._core.services.agent.set_model_setting(agent_name, None, model, effort)

    def get_project_model_setting(self, current_user: User, project_dirname: str, agent_name: str) -> ModelSetting:
        """What agent *agent_name* writes with in project *project_dirname*, where a chat does not set it. Full access.

        For a page that sets it. Its default is the setting of the app. NotFoundError for a dirname no project has.
        """
        self._ensure_access(current_user, project_dirname, AccessLevel.FULL)
        return self._core.services.agent.get_model_setting(agent_name, project_dirname)

    def set_project_model_setting(
        self, current_user: User, project_dirname: str, agent_name: str, model: str | None, effort: str | None
    ) -> None:
        """Set what agent *agent_name* writes with in a chat of project *project_dirname* that sets nothing itself. Full access.

        NotFoundError for a dirname no project has.
        """
        self._ensure_access(current_user, project_dirname, AccessLevel.FULL)
        self._core.services.agent.set_model_setting(agent_name, project_dirname, model, effort)

    def get_new_chat_model_setting(self, current_user: User, project_dirname: str, agent_name: str) -> ModelSetting:
        """What agent *agent_name* writes with in a chat of project *project_dirname* that is not made yet. Read access.

        For a form that writes the first message of a new chat: it shows the setting for each agent, and gives the
        picks of the user to `create_chat_with_message`. Such a chat sets nothing itself: `model` and `effort` are
        None. Its default is what the project gives: the setting of the project, else of the app, else the choice of
        the CLI. Nothing is stored. NotFoundError for a dirname no project has.
        """
        self._ensure_access(current_user, project_dirname, AccessLevel.READ)
        return self._core.services.agent.get_new_chat_model_setting(agent_name, project_dirname)

    def get_chat_model_setting(self, current_user: User, chat_key: ChatKey, agent_name: str) -> ModelSetting:
        """What agent *agent_name* writes with in chat *chat_key*. Read access.

        Its default is the setting of the project of the chat. A form that sends a message shows it for each agent:
        `send_message` and `ask` start an answer with its `used`. NotFoundError for a key no chat has.
        """
        self._ensure_access(current_user, chat_key, AccessLevel.READ)
        return self._core.services.agent.get_model_setting(agent_name, chat_key)

    def set_chat_model_setting(
        self, current_user: User, chat_key: ChatKey, agent_name: str, model: str | None, effort: str | None
    ) -> None:
        """Set what agent *agent_name* writes with in chat *chat_key*, picked or asked. Full access.

        Also for an agent that never wrote in the chat, such as one that another agent will ask there. NotFoundError
        for a key no chat has.
        """
        self._ensure_access(current_user, chat_key, AccessLevel.FULL)
        self._core.services.agent.set_model_setting(agent_name, chat_key, model, effort)

    # --- Questions between agents ---
    # The agent the user wrote to may ask other agents while it writes its answer. It does so through `aiwe ask` in
    # its shell, a client of the three methods here. No user acts in them: *answer_token* is the check. The app gives
    # an answer token to each run of an agent that writes an answer to the user, as `AIWE_TOKEN` in its environment,
    # and the token names that answer until the agent is gone or is being stopped. An agent that answers a question
    # gets no token, so it asks no one. `title_chat` takes the same token.

    def ask(self, answer_token: str, agent_name: str, text: str) -> Answer:
        """Ask agent *agent_name* the question *text*, for the agent that holds *answer_token*; return the answer, `writing`.

        The call does not wait: follow the answer with `get_asked_answer`. The answer holds the question in `question`
        and belongs to the answer the asking agent writes: `list_talk` gives it, and it is in no `list_messages`.
        *agent_name* is the name of an agent, matched without regard to case; *text* is stored as given.

        The asking agent acts for the users whose messages its answer answers: the user who wrote the first one, and
        each user who added one since. It may ask only an agent open to every one of them. A user deleted since
        counts as one no agent is open to. The rights are read at each call: an agent closed meanwhile is asked no
        more, and one it already asked ends its answer.

        The asked agent writes the answer as it writes any answer in the chat: in the project folder, whose files it
        may change, in the one session it has in the chat, and after the messages of the user and the answers to them
        that it has not seen. It sees no answer that is still being written, the asking agent's included, and none of
        the questions other agents asked. It writes with the model and the effort set for it in the chat: `used` of
        `get_chat_model_setting`. The app makes no
        commit around it: what it changes is in the commit of the answer it was asked for. It is stopped when that
        answer is stopped, and when that answer ends before it. When its answer is final, the app writes the chat to
        its text file, as `send_message` says.

        InvalidOperationError for a token no agent that may still ask holds, an empty text or one of whitespace only,
        a name no agent has, the asking agent itself, or an agent that writes in the chat now. ForbiddenError for an
        agent that is not open to every such user. The error for a wrong name and for such an agent names the agents
        the asking agent may ask, and no other.
        """
        asking = self._core.services.message.get_asking_answer(answer_token)
        authors = self._core.services.message.list_author_usernames(asking.key)
        agent = self._core.services.agent.find_agent(agent_name)
        askable = [
            other
            for other in self._core.services.agent.list_agents()
            if other.name != asking.agent_name
            and all(author is not None and self._core.services.agent.is_open(other.name, author) for author in authors)
        ]
        can_ask = f"you can ask {', '.join(other.name for other in askable) or 'no agent'}"
        if agent is None:
            raise InvalidOperationError(f"no agent is named {agent_name.strip()}: {can_ask}")
        if agent.name != asking.agent_name and agent not in askable:
            raise ForbiddenError(f"{agent.name} is not open to each user who wrote to you: {can_ask}")
        return self._core.services.message.ask(answer_token, agent.name, text)

    def get_asked_answer(self, answer_token: str, message_number: int) -> Answer:
        """Answer *message_number* to a question of the agent that holds *answer_token*, to follow it after `ask`.

        The token names the chat, so the answer is named by its number there alone: `message_number` of what `ask`
        returned. `writing` turns `done` with the text, or `failed` with the reason and the part of the answer the
        asked agent finished, if any. InvalidOperationError for a token no agent that may still ask holds: the asking
        agent is gone or is being stopped. NotFoundError for a number that is not of an answer to a question of that
        agent.
        """
        return self._core.services.message.get_asked_answer(answer_token, message_number)

    def stop_asked_answer(self, answer_token: str, message_number: int) -> None:
        """Stop the agent that writes answer *message_number* to a question of the agent that holds *answer_token*.

        The answer is named as in `get_asked_answer`. For a client whose asking agent no longer waits for the answer:
        nobody would read it, and the asked agent may still change files. The call does not wait: the answer is
        `writing` until the asked agent is gone, then `failed` with that as the reason. Nothing happens to an answer
        that is `done` or `failed`. InvalidOperationError for a token no agent that may still ask holds: the asking
        agent is gone or is being stopped. NotFoundError for a number that is not of an answer to a question of that
        agent.
        """
        self._core.services.message.stop_asked_answer(answer_token, message_number)

    # --- Agents in a project ---
    # The agents named on the answers of a project, the agents a form that sends a message offers, and the one it
    # starts on.

    def list_project_agents(self, current_user: User, project_dirname: str) -> list[Agent]:
        """Every agent, by name, for a client that names the agents of project *project_dirname*. Read access.

        For the names on the answers, and for the model settings of every agent: they are all the agents of the app,
        whoever each is open to. The agents the user may write to are those of `list_open_agents`. Each comes with
        its options. NotFoundError for a dirname no project has.
        """
        self._ensure_access(current_user, project_dirname, AccessLevel.READ)
        return self._core.services.agent.list_agents()

    def list_open_agents(self, current_user: User) -> list[Agent]:
        """The agents open to *current_user*, by name: the ones a form that sends a message offers. Any user may call.

        They are the same in every project. The list is empty for a user the admin opened no agent to: such a user
        writes to no agent, whatever their level in a project.
        """
        return self._core.services.agent.list_open_agents(current_user.username)

    def set_project_default_agent(self, current_user: User, project_dirname: str, agent_name: str | None) -> None:
        """Name agent *agent_name* as the default agent of project *project_dirname*; None names none. Full access.

        The project then gives it as `default_agent_name`. A form that sends a message starts on it in a chat with no
        message yet, and on the default agent of the app, the one of `list_project_agents` with `is_default`, when the
        project names none; a client picks the agent of each message, so the default binds nothing. A form starts on
        such an agent only for a user it is open to: for any other user it starts on no agent. The agent need not be
        open to the caller: naming it starts no run. The project names none again when the admin deletes the agent.
        NotFoundError for a dirname no project has, or a name no agent has.
        """
        self._ensure_access(current_user, project_dirname, AccessLevel.FULL)
        self._core.services.project.set_default_agent(project_dirname, agent_name)

    # --- Agents ---
    # An agent is one login to an AI source. Its kind is `claude-cli` or `codex-cli`. An agent is open to the users
    # the admin names, and only they write to it: the terms of a subscription forbid giving its account to another
    # person.

    def list_agents(self, current_user: User) -> list[Agent]:
        """Every agent, by name, each with its options. Admin only."""
        self._ensure_admin(current_user)
        return self._core.services.agent.list_agents()

    def create_agent(self, current_user: User, kind: str, name: str, options: str) -> Agent:
        """Add an agent of *kind* and return it. Admin only.

        The agent is open to no user, the admin included: `set_agent_access` opens it. *name* is what people see, and
        what an agent asks another agent by: lowercase letters, digits and dashes, with the spaces around it dropped.
        No two agents have the same name. The first agent of the app becomes its default agent, as
        `set_app_default_agent` says.

        *options* is what the kind takes, one option per line as `key=value`; the spaces around a key and a value
        are dropped, and so are empty lines. A value may hold any character but a line break. Both kinds take one
        option, `home_dir`: the absolute path of an existing folder, the CLI's home where the admin signed the CLI in
        to another account. With no `home_dir` the agent uses the login the server's account already has, and a
        `codex-cli` agent the Codex settings of that account too. The app never reads a login and does not check that
        it is there.

        InvalidOperationError for an unknown kind, a name not of lowercase letters, digits and dashes, a name another
        agent has, a line with no `=` or no key, a key given twice, a key the kind does not take, or a `home_dir` that
        is not such a path.
        """
        self._ensure_admin(current_user)
        return self._core.services.agent.create_agent(kind, name, options)

    def get_agent(self, current_user: User, agent_name: str) -> Agent:
        """Agent *agent_name*, with its options. Admin only. NotFoundError for a name no agent has."""
        self._ensure_admin(current_user)
        return self._core.services.agent.get_agent(agent_name)

    def update_agent(self, current_user: User, agent_name: str, new_name: str, options: str) -> None:
        """Give agent *agent_name* the name *new_name* and the options; its kind never changes. Admin only.

        Both values follow the rules of `create_agent`. With a new name, the answers the agent wrote, its model settings and
        the users it is open to all name it by the new one, the text files of the chats it wrote in too, and the old
        name is free again at once. *options* takes the place of all the options the agent has: an option left out is
        gone, so an empty text moves the agent to the login the server's account already has. NotFoundError for a name
        no agent has; InvalidOperationError for a new name not of lowercase letters, digits and dashes, one another
        agent has, a new name while the agent writes an answer, a line with no `=` or no key, a key given twice, a key
        the kind does not take, or a `home_dir` that is not the absolute path of an existing folder.
        """
        self._ensure_admin(current_user)
        self._core.services.agent.update_agent(agent_name, new_name, options)

    def list_agent_access(self, current_user: User, agent_name: str) -> dict[str, bool]:
        """Every user of the app, by username, with whether agent *agent_name* is open to them. Admin only.

        The admin is among them. NotFoundError for a name no agent has.
        """
        self._ensure_admin(current_user)
        return self._core.services.agent.list_access(agent_name)

    def set_agent_access(self, current_user: User, agent_name: str, username: str, allowed: bool) -> None:
        """Open agent *agent_name* to user *username*, or close it when *allowed* is false. Admin only.

        A user the agent is open to writes to it in every project where they have `full`: through `send_message` and
        `send_proposal`. The admin opens an agent to themselves the same way. The change holds from the user's next
        message. An answer the agent writes for the user goes on to its end; a message added to it, and a question
        of its agent to another agent, are checked anew. A call that changes nothing is a no-op. NotFoundError for a
        name no agent has, or an unknown user.
        """
        self._ensure_admin(current_user)
        self._core.services.agent.set_access(agent_name, username, allowed)

    def set_app_default_agent(self, current_user: User, agent_name: str) -> None:
        """Make agent *agent_name* the default agent of the app, in place of the one that was. Admin only.

        The agent then has `is_default`. While the app has agents, exactly one has it: the first agent added, until
        this call names another. A form that sends a message starts on it in a chat with no message yet, in every
        project that names no default agent of its own with `set_project_default_agent`. NotFoundError for a name no agent has.
        """
        self._ensure_admin(current_user)
        self._core.services.agent.set_default_agent(agent_name)

    def delete_agent(self, current_user: User, agent_name: str) -> None:
        """Delete agent *agent_name*. Admin only.

        Only the app's record goes, and with it the model settings of the agent in every scope and the list of the
        users it is open to: the folder and the login of a CLI agent stay on the server. A project that named it as
        its default agent names none.
        NotFoundError for a name no agent has; InvalidOperationError for an agent with a message in a chat, and for
        the default agent of the app while it has another agent: `set_app_default_agent` first names another.
        """
        self._ensure_admin(current_user)
        self._core.services.agent.delete_agent(agent_name)

    def check_agent(self, current_user: User, agent_name: str) -> AgentCheck:
        """Check that agent *agent_name* works, and return what the check gave. Admin only, and the agent open to the admin.

        Nothing is stored. The call may take up to 2 minutes. The agent answers one short prompt, in an empty folder,
        with its login and the options it gets when it writes a message: a real run, which spends a little of the
        account's limit. So the admin checks only an agent that is open to them; `list_software` tells of any agent
        whether its CLI is on the server. A check that fails is a result with `ok` false and the reason as its
        output: the CLI missing, no login, no answer in time. NotFoundError for a name no agent has; ForbiddenError
        also for an agent that is not open to the admin; InvalidOperationError while the CLI of the agent is being
        updated by `update_cli`.
        """
        self._ensure_admin(current_user)
        self._ensure_open(current_user, agent_name)
        return self._core.services.agent.check_agent(agent_name)

    def reload_models(self, current_user: User) -> list[ModelsReload]:
        """Ask the CLI of every agent again which models it offers, wait for the answers, and tell what changed. Admin only.

        The app asks a CLI at its start and when an agent gets a login, so a model that came out since shows only
        after this call. It takes seconds, a minute at most, and spends nothing of an account's limit. It works while
        agents write: an agent keeps its list until the new one comes, and keeps it when its CLI gives none. Each
        agent, by name, comes with the list it has now, the models that came and went by this call, and the error
        when its CLI gave no list. InvalidOperationError while a CLI is being updated by `update_cli`, which reloads
        the lists itself.
        """
        self._ensure_admin(current_user)
        return self._core.services.agent.reload_models()

    # --- Software ---
    # The programs of the server that the app and its agents run. The app installs none and stores nothing of them.

    def list_software(self, current_user: User) -> list[Software]:
        """Every package the app or its agents run on the server, and which of its commands are there. Admin only.

        A package comes with what does not work without it, with each of its commands: the path the command has in
        the `PATH` of the app, or None for a missing one, and with its installed version, or None when its first
        command is missing or tells none. An agent looks in the same `PATH`. The list is fixed: `git`, the `claude`
        and `codex` CLIs, `uv` and `poppler`. Each call looks again, so a program installed or updated meanwhile shows
        at once, unless its folder is not in the `PATH` the app started with. The call runs each package once for
        its version, which takes about a second.
        """
        self._ensure_admin(current_user)
        return self._core.services.agent.list_software()

    def update_cli(self, current_user: User, cli: str) -> CliUpdate:
        """Update the CLI *cli*, `claude` or `codex`, on the server by its own update command. Admin only.

        The call waits for the command, up to 10 minutes, then asks every agent of that CLI again for its models,
        up to a minute more. With no newer version the command changes nothing. It replaces the CLI for every user of
        the server's account, and works only where that command works: a CLI installed by a package manager tells so
        in the output. A failed update is a result with `ok` false and the output of the command.
        While it runs, a message to an agent of that CLI fails at once and tells why; the user sends it again later.
        A check of such an agent and `reload_models` are refused. NotFoundError for any other name;
        InvalidOperationError while an agent of that CLI writes or is checked, and while it is being updated.
        """
        self._ensure_admin(current_user)
        return self._core.services.agent.update_cli(cli)

    def get_search_path(self, current_user: User) -> list[str]:
        """The folders `list_software` looks in, in order: the `PATH` of the app's process. Admin only.

        It is set when the app starts: a folder added to the `PATH` later is there only after a restart of the app
        from a shell that has it.
        """
        self._ensure_admin(current_user)
        return self._core.services.agent.get_search_path()

    # --- Access rules ---

    @staticmethod
    def _ensure_admin(current_user: User) -> None:
        """ForbiddenError unless *current_user* is the admin."""
        if not current_user.is_admin:
            raise ForbiddenError("only the admin may do this")

    def _ensure_access(self, current_user: User, key: str | ChatKey | MessageKey | ProposalKey, need: AccessLevel) -> AccessLevel:
        """The level of *current_user* in the project *key* names or is in, when it is enough for *need*.

        *key* is the dirname of a project, or the key of a chat, a message or a proposal. It names its project, so
        nothing is read to find it: the thing itself may not exist, which the service that is called next tells.
        NotFoundError for a user with no access, with the text of a thing that does not exist, so the answer does
        not tell that it does. ForbiddenError for a user whose level is below *need*.
        """
        if isinstance(key, str):
            project_dirname, thing = key, f"project {key}"
        elif isinstance(key, ChatKey):
            project_dirname, thing = key.project_dirname, f"chat {key.chat_number}"
        elif isinstance(key, MessageKey):
            project_dirname, thing = key.project_dirname, f"message {key.message_number}"
        else:
            project_dirname, thing = key.project_dirname, f"proposal {key.proposal_number}"
        level = self._core.services.project.get_access(project_dirname, current_user.username)
        if level is None:
            raise NotFoundError(f"{thing} not found")
        if not level.covers(need):
            raise ForbiddenError(f"you may only {'read' if level == AccessLevel.READ else 'propose in'} this project")
        return level

    def _ensure_open(self, current_user: User, agent_name: str) -> None:
        """ForbiddenError unless agent *agent_name* is open to *current_user*; NotFoundError for a name no agent has."""
        self._core.services.agent.get_agent(agent_name)
        if not self._core.services.agent.is_open(agent_name, current_user.username):
            raise ForbiddenError(f"{agent_name} is not open to you: the admin opens an agent to a user")
