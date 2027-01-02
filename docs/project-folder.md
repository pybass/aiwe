# Project folder

How a project and its folder are named, what the app keeps in the folder, who may change it, and how the
app shows its files.

A project folder is useful without the app. Copied to another computer, it still holds the files,
their history and the chats, and an agent started there can read them all.

## Files

- `README.md`: the front page of the project, for people: what the project is, its key facts, links
  to its important files. The user and agents edit it. Agents read it at the start of every run.
  Created as `# <title>`.
- `RULES.md`: the rules of the project for its agents. Created empty; a folder with none gets an empty
  one when the app starts. More under [Rules of a project](#rules-of-a-project).
- `AGENTS.md`: the app's rules for agents, with the rules of the server and of the project in them.
  The app writes it again when it starts and before every run of an agent, when its text is not
  current; nobody else edits it. It is not in the history.
- `.gitignore`: created with `/AGENTS.md` and `.DS_Store`; after that it is the project's file.

The rules for agents live in the template of `AGENTS.md`,
[AGENTS.template.md](../src/aiwe/core/features/project/AGENTS.template.md). A rule that holds only at
times comes with the message it holds for, and is not in the template: how to name a chat, and how to
answer another agent.

## Rules of a project

- `RULES.md` holds the rules the users of a project set for its agents: what tells an agent how to
  work goes there, not in `README.md`. An agent writes it in a chat, when a user asks for a rule.
- The app puts its text into `AGENTS.md` of the project. So a change, one made by hand too, holds
  for every run of an agent that starts after it. The rules do not change how the app works.
- The app does not check its size: the agent is told to keep it under 8 KB. A Codex CLI reads only
  the first 32 KiB of `AGENTS.md`.
- What a user asks an agent to remember, the agent writes to `RULES.md` when it is a rule, and
  otherwise to `README.md` or the file the user names.

## The system project

- The app makes one project by itself, with the folder name `system`: when the first admin is created, or
  at a start on a server whose admin has none yet. The admin is its manager. In all else it
  is a project like any other: chats, files, history, access, its own `RULES.md`.
- It has one more file, `SERVER-RULES.md`: the rules of the server, which the admin sets for every
  agent in every project. Created empty; the folder gets an empty one when the app starts. It is
  written, read and kept short like `RULES.md`.
- The app puts its text into `AGENTS.md` of every project, as a section of its own, before the rules
  of the project. An empty file gives no section.
- Where `RULES.md` of a project says otherwise, the rule of the project holds. The rules of the
  server do not change how the app works.
- "Add a rule" there goes to `RULES.md`, as in every project. The agent writes `SERVER-RULES.md` only
  when the user asks for a rule for all projects or all agents.
- `AGENTS.md` of the system project differs in two places. It tells what `SERVER-RULES.md` is for. And
  it lets the agent read and change files outside the folder, on the whole server: such a change has
  no history, so the agent names it in its answer.

## Title and folder name

- A project has a title and a folder name. The title is what people see: any text. The folder name is
  the name of `projects/<folder name>/`, and it stands in the address of the project.
- A manager changes each of them in the settings of the project.
- A new title changes nothing in the folder: `README.md` keeps its heading.
- A new folder name renames the folder. The files, their history and the chats move with it.
- The app refuses a new folder name while an agent writes in the project: its CLI works in the folder.
- The old address is not kept. An address of a page, a chat or a file of the project then leads nowhere,
  or to a project that took the folder name since. A link `chats/<chat number>` written in the project
  still works: it names no folder.
- An agent goes on in the session it has in a chat: its CLI finds a session by its id, not by the folder.
  It may still try a path it remembers from before.
- The folder name of the system project does not change: the app finds that project by it.

## `.aiwe`

`.aiwe/` is the app's own place in a project folder. The app makes it with the first upload or the
first chat file.

- It is outside the history. A `.gitignore` inside it says so, not a line in the `.gitignore` of the
  project: that file is the project's, and may lose the line.
- `chats/`: a copy of every chat outside the trash as text, one file per chat, `<chat number>.txt`. The
  app writes it from the database; agents only read it. With it a copied folder holds its chats, and
  an agent started there needs no app to read them.
- A chat file is made for an agent that searches: plain text, the title first, then each message as
  written, under a line that says who wrote it, to whom, and what it answers. The questions of the
  agents and the answers to them are in it. A proposal is not: no agent gets one. Neither is a side chat.
- The app writes a chat file whole when a user sends a message, when an answer in the chat ends, when
  the user renames the chat and when the admin renames an agent that wrote in it, and every file at a
  start. It never reads one back. The file lacks an answer that is still written.
- A `.ignore` in `.aiwe` lets search tools into `chats/`. ripgrep and the search of the Claude CLI
  skip what git ignores, a folder given by name too; git does not read `.ignore`.
- `trash/chats/`: the files of the chats in the trash, in the same form. The app moves a file there
  when its chat goes to the trash, and back when the chat is taken out. So a copied folder holds these
  chats too. More on the trash in [chats.md](chats.md).
- The `.ignore` does not open `trash/`, so those tools skip it: an agent that searches the chats finds
  no chat of the trash. It may still read a file there by its path.
- `uploads/`: the files a user sent with a message or a proposal. Only the app adds a file, under the
  name the user gave; a taken name gets `-2`, `-3` before its suffix. The app never overwrites one. Once its
  message is stored, the app deletes one only when a user asks: it may be the user's only copy.
- The files of a message come to the server in parts, before the message. Until it comes they lie in `uploads_tmp/`
  in the data dir, so a project holds no file still on its way. The app sets no limit on their size.
- The files of a message all arrive with it, or none is kept. What a cancelled or failed upload left is deleted at
  once. What is left by a closed page, a Cancel with no connection or a lost sign-in is deleted by a later upload,
  in any project, once nothing came for a day.
- A message keeps the paths of its files. An agent gets them after the text of the message.
- An agent moves a file the project will keep into the project. The message still names the old path.
- `drafts/`: previews, test conversions, variants to choose from, and big files built again and again,
  which agents make for the user to look at. The app makes the folder before an agent starts.
- All chats share `drafts/`, as they share the project. An agent links a draft in its answer, and moves
  it into the project when the user takes it.
- Work the user asked for is not a draft, even while it still changes: it goes into the project, where
  the history keeps its versions. A change the user wants to see before it is made goes into
  `drafts/`.
- `scratch/`: the working files of agents, one folder per chat, `<chat number>/`. The app makes the folder
  before an agent starts. The agents of one chat share it, those of its side chats too.
- An agent gets the folder as `TMPDIR`, so the temporary files of the commands it runs land there, not
  in the temp folder of the system. The CLI of an agent still keeps its own temporary files where it
  likes.
- The app never cleans `drafts/` or `scratch/` by itself. An agent deletes what it no longer needs, and
  a draft only once the user needs it no more.

## History

- Each folder is a local git repository, made with the project. The first commit is `New project`.
- Only the app commits. Agents may read the history, never change it.
- The app ignores the git config of the server's account and commits under its own name.
- There is no remote: the history is not a backup.
- The app commits the folder twice for every answer of an agent to the user: before the agent starts,
  and when the answer is final, a failed or stopped one too. What an agent it asked changed is in the
  second commit.
- The first commit holds what changed outside a message, such as a file the user edited by hand. It
  is named `Changes outside a chat`.
- The second commit holds all that changed while the agent wrote. Its subject is the first line of
  the user's message; its body names the chat, the agent and the message. So an agent finds a
  version by what the user asked.
- An answer in a [side chat](chats.md#commands-and-side-chats) has the same two commits. The body of the second one names
  the side chat too. Its subject is the user's message there, which no chat file holds.
- With no change there is no commit, and none for an answer stopped before its agent started.
- A commit, the first one too, may hold what another agent wrote at the same time. The history cannot
  tell who wrote a change.
- A git error before the agent starts fails the message, and the agent does not start: it must not
  change files while the history does not work.
- A git error after the agent ended leaves the message as it is. The app prints the error to its
  output, and the next commit takes the changes.

## Showing files

- The list of projects shows each with what its `README.md` says it is: the first paragraph after the
  title. Under it stand its open chats where something happened last, three at most: no
  [finished](chats.md#finishing-a-chat) one, none of the trash, and not the
  [project chat](chats.md#the-project-chat).
- The project where something happened last comes first. A finished chat counts here, so to finish a chat
  does not move its project. A project with no chat stands by its creation.
- A chat there shows its mark and how long ago something happened in it, as in
  [the list of chats](chats.md#the-list-of-chats). The marks are those of the moment the page was
  loaded. A project with a mark at one of the chats shown stands on a tinted band.
- A project where the user only reads or only proposes is marked so in the list. A user who may create a
  chat in a project has a link for it there.
- The list names the other users of the project, not the one who looks, each after an icon of their
  [role](users.md#access-to-a-project). Every user of the project sees the roles. Managers come first,
  readers last.
- A page of a project takes the whole window, with the files at the left and the chats at the right. A button in
  the header hides both, so the page takes their room too. The browser keeps that, one choice for every project.
- The address of a project shows its `README.md`. In a window with no room for the files and the chats beside the
  page, as on a phone or a small tablet, it lists the chats and the files of the project, and the file opens from
  that list.
- The files of a project are read from the disk at every request: agents change them at any time.
- The tree of files on a page is read again when the user sends a message, when an answer ends, and
  when the user asks for it. It is not read while an agent writes: that would walk the folder every
  second.
- The tree reads a folder only once the user opened it: a folder may hold thousands of files. It starts
  with the folders on the way to the shown file open.
- Under an answer to the user the chat lists the files of the commit made when the answer ended: new,
  changed and deleted. A new or changed file has a link. A moved file is a deleted one and a new one.
- The list is kept with the answer, so a page asks git nothing. It holds what the commit holds: the
  work of another agent may be in it, a file that a commit for another answer took first is not, and
  after a git error it is empty.
- A path from a client must stay inside the project folder after every `..` and symlink is resolved.
  A `.git` folder is never listed or served.
- The tree has two views. The main view is made for a person. `README.md`, `RULES.md` and
  `SERVER-RULES.md`, which the app makes only in the system project, come first, then the folders and
  the files of the project, then `uploads/` and `drafts/` of `.aiwe`. Each of these has an icon.
- The main view leaves out `AGENTS.md`, every name that starts with a dot, and with it the rest of
  `.aiwe`. It also leaves out a folder that holds nothing but such names.
- `Show all` gives the folder as it is on the disk, with `.aiwe` whole, as its last folder. The browser
  keeps the choice, one for every project.
- A file the main view leaves out still opens by its link.
- The tables of a Markdown file are shown as [in a chat](chats.md#showing-messages).
- A file in the tree has a menu. It names the size of the file and how long ago it changed, copies its
  path, and downloads the file. The tree fetches a menu when the user opens it.
- A writer or a manager deletes a file from its menu. Only a file the main view shows goes, and not
  `README.md`, `RULES.md` or `SERVER-RULES.md`: the rest is the app's or the agents'. No folder is
  deleted: one left empty leaves the main view by itself.
- A deleted file of the project stays in the history as the last commit took it; what no commit took
  is lost. An upload or a draft is outside the history and gone for good. The app asks before it
  deletes, and says of a file of `.aiwe` that it cannot be brought back.
- A message that named a deleted file keeps the path, which then leads nowhere.
- A sound file, such as `.mp3` or `.wav`, has a page with a player. In a Markdown file a link to a sound of the project
  that stands alone in a paragraph or a list item has a player under it. A link inside a sentence stays a link. The
  same holds [in a chat](chats.md#showing-messages).
- A sound that starts pauses the one that plays.
- A link to a sound may end with a moment in seconds: `audio/gain.mp3#t=4.1`. A click plays the player of that sound in
  the same text from there. With no such player it opens the page of the sound, at that moment. A player under such a link
  starts there too.
- A button beside a player copies the path of the sound with the moment the player stands at. The path starts at the
  project folder, as a user gives it to an agent: [Links](chats.md#links). A space in it is copied as `%20`.
  As a link in a Markdown file of a subfolder it needs a `/` in front.
- A project file may come from a tricked agent. Markdown is shown with its raw HTML as text, and a
  file opened by itself is served in a sandbox, so that neither runs a script.
- A page loads images only from the app. An image from another site could carry the user's data
  away in its address.
