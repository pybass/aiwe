# Agents

How agents work in aiwe, in detail. The files an agent finds in a project are in
[project-folder.md](project-folder.md). How a chat is named, listed and shown is in
[chats.md](chats.md). Who may write to an agent is in [users.md](users.md).

## Principle

- An agent must work here as well as when used directly, such as in its own CLI. The app may slow it
  a little, never make it worse. Every decision must keep this. The one exception is an agent that
  [answers in taskwe](#answering-in-taskwe): it is isolated on purpose.

## Kinds and logins

- An agent is `claude-cli` or `codex-cli`: a CLI on the server. No API agent is built yet, but API
  agents will come.
- An API agent will work by a key, which the app keeps. The user cannot pick it: it works only when a
  CLI agent asks it, and knows only the question it got.
- Not every agent is a CLI. An API agent will have no project folder, no session and no home folder.
  Code that holds only for a CLI must choose by the agent's kind, never assume it for every agent.
- The name of an agent is lowercase letters, digits and dashes, and no two agents have the same one:
  an agent asks another by its name.
- The admin may change the name, but not while the agent writes an answer. The answers it wrote, its
  model settings and the users it is open to follow the new name.
- An agent holds the options its kind takes, one per line as `key=value`. An option the kind does not
  take is refused: a mistyped key would otherwise run the agent with the wrong login.
- A CLI agent uses the login the server's account has, or one in a home folder of its own, given as
  the option `home_dir`.
- A Claude CLI runs with the agent's login and none of the settings of the server's account.
- A Codex CLI has no such switch: it runs with the settings of its home folder. With no folder of
  its own, those are the settings of the server's account, its hooks and rules included.
- The admin's check of an agent is a real run: it spends a little of the account's limit. So the
  admin checks only an agent that is open to them.
- An agent that wrote in a chat, or in a side chat that is not deleted, cannot be deleted: its answers name it.

## Models and effort

- The models and effort levels of an agent come from its CLI, never from the code. The app asks the
  CLI in the background, at a start and when an agent gets a login, and keeps the answer in memory.
  An agent with no list still runs: its CLI then chooses.
- The admin asks every CLI again with Reload models, and the app does so after an update of a CLI. An
  agent keeps its old list until the new one comes, and when its CLI gives none. Reload models shows,
  for each agent, the models that came and went, or why its CLI gave no list. A new login is the
  exception: its agent has no list until the CLI answers, since another subscription may offer other
  models.
- Codex keeps its list of models for about 5 minutes. A Codex model that came out since shows with
  Reload models only after that.
- A model goes by its exact name, such as `claude-opus-5-5`, never by an alias the CLI moves to a newer
  model, such as `opus`. So a setting stays on the model the user picked, and an answer tells which
  model wrote it.
- The model and effort of an agent are set in three scopes: the app, by the admin, a project,
  and a chat. An agent that writes in a chat takes the setting of the chat, else of the project,
  else of the app, else the choice of its CLI.
- A scope stores only what was set there, never a copy of a wider one. So a changed default holds
  at once in every chat that sets nothing itself.
- The model settings are the same for every user. A manager sets them in a project, and a writer or a manager in a chat.
- The form that sends a message names the setting of each agent in its line: the picked one and each
  [helper](chats.md#picking-an-agent). A click on it opens the lists of that agent. A change is saved by itself, not
  with a message. So the user sets the model of a helper before the message goes.
- A new chat is not made until its first message, so nothing can be saved for it. A change on its page
  goes with that message, and is stored as the setting of the chat before the agent starts.
- A setting that names a model or an effort the CLI no longer offers is passed over, as if not set.
- A run names its model and effort, and the answer keeps them. With none named, the CLIs differ in
  what a resumed session runs on.

## Memory in a chat

- A CLI agent has one session of its CLI in each chat. Every message to it resumes that session, so
  it remembers its own work there.
- With a message the agent gets what it has not seen of the chat: the messages of the user and the
  answers of other agents, each with its author.
- A run that was killed or broke keeps its session. With its next message the agent learns that
  its last answer did not finish, and why.
- A run whose CLI never started keeps no session, and neither does one cut by a kill of the app
  itself. The agent is not told of such a run.
- A CLI that lost its session ran nothing. The agent starts again with the whole chat.

## Writing a message

- An agent writes its message in a thread, outside any request. The message is `writing`, then
  `done` with the text or `failed` with the reason. A failed message keeps the part of the answer
  the agent finished.
- One agent writes one message at a time in a chat. Two agents may write in one chat at once.
- While an agent writes, the chat shows its steps: each finished piece of text and each tool call.
  The steps live in memory and are gone when the message is final.
- The last step may be what the agent is on now: the text it has written so far, with both CLIs. A
  Claude CLI also tells when it thinks and when it writes the arguments of a tool call. A Codex CLI
  prints nothing then, so the chat shows only the time.
- A failed run stays failed: the app never runs it again, since it may have changed files.
- While the CLI of the agent is being updated, the message fails at once and says why. The user sends
  it again later.
- At a start the app fails every message left `writing`. At a stop it kills the agents and waits
  until their messages are stored.
- `messages` alone holds the meaning of a chat. `agent_runs` and `agent_events` record how an
  agent worked: every run of a CLI and every line it printed, but the pieces of a text or a call
  that it prints whole in a later line. Only the runs [for taskwe](#answering-in-taskwe) are left out.
  The runs in side chats are in them too, until the side chat is [deleted](chats.md#commands-and-side-chats).
  They are kept to study later how well the agents work and ask each other. A person or an agent reads
  them by hand; the app does not.

## Adding to a message

- A message to an agent that writes an answer to the user in the chat starts no new answer. The agent
  gets it in the run that goes on, and the message it writes answers this one too.
- The agent takes it at its next step, between two tool calls. A message that comes after the last
  step gets a turn of its own in the same run. The agent's message is then the answers of all turns.
- A Claude run does not end while a command the agent left in the background still runs. A
  message that comes then gets a turn at once. A Codex run ends with its last turn.
- A model or effort set meanwhile does not reach it: the run goes on as it started.
- An agent whose run got to the end has seen what was added. After a failed run the app cannot
  tell, so the agent gets it again with its next message, as a message it has not seen.
- The message fails when any turn fails or is stopped. It keeps the answers of the turns that
  ended well, so no finished answer is lost.

## Waiting for an agent

- What an agent does never makes the app refuse a message of the user. An agent that cannot take it into what it
  writes now answers it later: while it answers a question of another agent in the chat, while it is being stopped,
  and once it gave its answer and only ends.
- The answer to such a message stands in the chat at once and waits. It says what the agent does now, and the agent
  starts on it by itself once it is free.
- More messages to the agent are added to the answer that waits, as to one that is being written.
- When the agent starts, it also gets what came into the chat during the wait, such as an answer another agent gave
  meanwhile. An answer that is still written then, such as that of the agent that asked, is not in it.
- It writes with the model and effort set when the message was sent. A change during the wait does not reach it.
- A stop ends the wait and nothing else: the agent goes on with what it writes now, and nothing is committed. The message
  stays in the chat, and the agent gets it with its next one.
- An answer that waits when the app stops fails, as one that is being written. The agent gets the message with its
  next one.

## Asking another agent

- The picked agent asks another only when the user's words tell it to. An agent never works unless
  picked or asked.
- The agent the user wrote to asks another agent with `aiwe ask <agent> "<text>"` in its shell. The
  command only talks to the app, and the app runs the asked agent. An agent never starts the CLI of
  another agent itself.
- A run that answers the user gets a token in its environment, and `aiwe ask` names the answer by it.
  An asked agent gets no token, so it asks no one.
- An agent asks only the agents that are open to the user it answers:
  [users.md](users.md#access-to-an-agent).
- A message may tell the agent to work together with helpers: the form [adds such a line](chats.md#picking-an-agent).
  The agent then decides how to use them, by the task: to work apart and compare, to split the work, or to do it and
  have it checked. The user's words on how to work win over its choice.
- It gives each helper a real task, in one round. More rounds, such as a debate or a check in a loop, come only when
  the user asks for them. Only the agent that answers changes files, unless the user says otherwise.
- Its answer says in one line how the agents worked, and names what they disagree on and the checks that failed.
- The agent is told these rules of work with helpers, and the app enforces none of them.
- The question and the answer to it stay in the chat, folded in the answer they were asked for.
  No agent gets them among the messages it has not seen.
- An asked CLI agent answers as a picked one does: in the one session it has in the chat, after what it
  has not seen of the chat. It does not see the answer the asking agent still writes.
- It writes with the model and effort set for it in the chat, as a picked agent does.
- Different agents may be asked at once. A question to an agent that writes in the chat, or has an answer that waits there,
  is refused: if questions waited, two agents could wait for each other forever.
- A message of the user to an agent that answers a question [waits](#waiting-for-an-agent): that answer goes to the
  asking agent.
- An asked agent ends with the answer it was asked for, at the latest. A stop of that answer stops it,
  and so does the end of the asking agent. It is also stopped when its `aiwe ask` is cut off: nobody
  would read the answer.
- The Claude CLI ends a command of an agent after 10 minutes at most. The app raises that limit to a
  day, and the agent asks for the long time itself.

## Side chats

- One agent writes in a [side chat](chats.md#commands-and-side-chats): the one picked when the command was sent. It has a
  session of its own there, apart from the one it has in the main chat. So it may write in both at once.
- It writes with the model and effort set for it in the main chat when the message is sent.
- It reads the main chat from its text file, so it does not know an answer that is still written there.
- It asks no other agent, and does not name the main chat.
- It is told to change files of the project only when the user asks for it in the side chat. The app does not enforce
  this. It commits the project folder [around the answer](project-folder.md#history), so a damaged file comes back.
- After an answer that failed or was stopped, the agent gets that message again with the next one, and learns why the
  answer did not finish.
- An answer that is being written when the app stops fails.

## Wrapping up a chat

- The agent of [`/wrapup`](chats.md#commands-and-side-chats) is told all of this, and the app enforces none of it.
- Its first answer only proposes, in one numbered list. The user agrees to all, picks some, or corrects them, such as "1
  and 3, and make 2 shorter". Only then does the agent change, move or delete files, those in `.aiwe/` too.
- To save, it proposes only what will be needed again and is not in the files yet, and a line of a file that the chat proved
  wrong. It gives the fact and the file, not the exact text, and shows the text once it is written.
- To delete or move, it proposes files of the project, the drafts of the chat, and the files the user sent there. The
  working files of the chat are one proposal, with their size.
- It looks for the name of each such file in the other chats, those in the trash too. It leaves out a file that another chat
  uses or may use, and a draft when it cannot tell which chat made it. When the project needs such a draft or sent file, it
  proposes to copy it.
- It says of a file to delete in `.aiwe/`, or of one that git ignores, that the app cannot bring it back.
- It deletes no working files when some were added or changed after the proposal: another agent may be working with them.

## Answering in taskwe

- [taskwe](https://github.com/pybass/taskwe), a task manager on the same server, has a chat for each of its
  users, and agents of aiwe answer there. taskwe keeps the chat. Its server sends aiwe each message of a user,
  asks for the answer, and may stop it.
- The admin sets on the taskwe page the agent that answers each user, with its model and effort. Who may have
  one is in [users.md](users.md#access-to-an-agent). It has nothing to do with the model settings of projects.
- Each message starts a new session. The agent knows only what taskwe sends with the message, and follows the
  instructions of taskwe in place of those of its CLI.
- The agent is isolated: it has the tools of taskwe, over MCP, and reaches no file, command or project of the
  server. A Codex CLI keeps a few tools of its own, and none of them reaches the server.
- taskwe sends a short token of the user with each message, and the agent calls the tools with it. The token
  stands in the environment of the CLI, never on its command line, which every user of the server may read.
- An agent whose CLI does not connect to the tools of taskwe fails: it could otherwise say that it did what it
  did not.
- An agent writes one answer to a user at a time. The answer is `writing`, then `done` or `failed`. It fails
  after 5 minutes, and when the user stops it. What the agent did by then stays.
- The latest answer to each user lives in memory. A restart of the app forgets it.
- Nothing of the talk is stored, the record of the run included: other agents can read the database, and the
  talk is private. So a bad answer cannot be studied later.

## Ending a CLI

- A CLI runs in a process group of its own. Only that group gets a signal, never a process found by
  name: the server's account runs the same CLI for itself.
- The CLI is asked to end before it is killed, so that it ends the commands it started.

## Stop by the user

- The user stops an agent that writes a message, and with it the agents it asked. The message stays
  `writing` until the CLI is gone, then fails with the reason `stopped by the user`.
- A stop undoes nothing. The changed files stay, and the agent remembers the work it did.
- The agent learns of the stop with its next message in the chat, unless the stop came before its
  CLI started.
- A stop of an answer that [waits](#waiting-for-an-agent) ends the wait.
- A stop of a message that is done or failed does nothing: the button on a page may be a second old.

## Updating a CLI

- The admin updates `claude` or `codex` on the Software page. The app runs the CLI's own update command,
  and shows what it printed. With no newer version it changes nothing. It works only where that command
  works: a CLI installed by a package manager tells so in the output.
- The update replaces the CLI for the whole account that runs the app, not for one agent.
- The app refuses the update while an agent of that CLI writes or is checked.
- While the update runs, the app starts no run of that CLI. The check of its agents and Reload models are
  refused.
- When the update ends, the app asks every agent of that CLI for its models again.
- Claude Code also updates itself in the background. The app does not turn that off.

## Changing an adapter

- CLIs change between versions. Check the flags and the output against the real CLI when an
  adapter changes.
- The Codex adapter talks to `codex app-server`, which Codex marks as experimental.
- The flags of an [isolated agent](#answering-in-taskwe) name what is off, so a new version of a CLI may bring a
  tool that is on. Ask such an agent for its tools, and for a file named in the message as `@/path`: the Claude
  CLI puts such a file into the message itself, with no tool.
