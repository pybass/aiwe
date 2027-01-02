# Chats

How chats behave in aiwe, in detail: how a chat is made, their titles, the project chat, the agent a chat
starts on, the form that sends a message, the bar over it, commands and side chats, dictation, their list, how a
chat is finished, the trash, how a chat shows its messages, and the links to a chat, to a message and to a moment
of a sound. How agents write in a chat is in [agents-work.md](agents-work.md).

## Creating a chat

- `New chat` opens a page with the form, and makes no chat. The first message sent there makes the chat.
  For a proposer the first proposal does.
- The chat is stored together with that message or proposal: one the app refuses leaves no chat.
- So no chat is made empty. A chat has nothing in it only when its one proposal was declined or deleted.
- The models picked on that page go with the first message:
  [agents-work.md](agents-work.md#models-and-effort).

## Naming a chat

- A chat starts with no title. The agent that answers the user there names it with
  `aiwe title "<title>"` in its shell, by the token of its run. An asked agent has no token, so it
  names no chat.
- While a chat has no title, an agent that starts an answer to the user there is told so, with the
  rules for a title. It may wait for a message that tells the topic.
- An agent names a chat once: the app refuses a title for a chat that has one. After that only a
  writer or a manager changes the title.
- A writer or a manager renames a chat at any time, also while an agent writes there: no session
  of a CLI depends on the title. A proposer names only a chat that has no title.
- A title is one line. A chat with no title shows as `Untitled`: on a page, in its text file and in
  a commit.

## The project chat

- Every project has chat 0, for requests about the project itself: its `README.md`, its rules, the order
  of its files, cleanup. So such a request does not land in a chat about something else.
- It is there in every project, new and old, with no setup. It is stored with its first message, as any
  chat. Until then its page is like the page of a new chat. For a manager it has a line that says what
  the chat is for.
- It has no title, and no agent gives it one. It shows as `Project` wherever a title stands: on a page,
  in its text file and in a commit. A page shows an icon beside the name.
- It cannot be renamed, finished or put in the trash.
- Only a manager writes there: to agents, a stop, the models of the chat, the marks it clears. Nobody
  writes a proposal there. Who is a manager is in [users.md](users.md#access-to-a-project).
- Only a manager sees it in the list of chats. Any user of the project reads it by its link.
- It is not content: the list of projects does not show it, and what happens in it does not move the
  project up there.

## Picking an agent

- The form of a chat offers only the agents open to the user: [users.md](users.md#access-to-an-agent).
- It starts on the agent written to last in the chat.
- A chat with no message starts on the default agent of its project, which a manager
  names in the settings of the project. A project that names none starts on the default agent of the app.
- The form starts on such an agent only when it is open to the user. Else it starts on no agent, and
  the user picks one.
- While the app has agents, one of them is its default agent: the first agent added, until the admin
  makes another the default. It cannot be deleted while there is another agent.
- The default binds nothing: the user picks the agent of each message.
- The line under the message reads as a sentence: `To`, a list with the agent that answers, and what that agent
  writes with.
- A faint plus after it adds a helper for the message: another agent open to the user. The line then goes on with
  `with codex`, what that agent writes with, and a cross that takes the helper back. With several agents to add, the
  plus lists them.
- A message with helpers ends with a line that tells the picked agent to work together with them, such as
  `Work on this together with codex.` The line is words of the user like any other. How the agent works with a helper
  is in [agents-work.md](agents-work.md#asking-another-agent).
- The helpers hold for one message: a sent message leaves none. A [command](#commands-and-side-chats) takes none.

## The form

- The form that sends a message is one line while it is out of focus and holds nothing to send, so the
  messages get its height.
- Writing needs no click: a character typed while no field has the focus opens the form and lands in
  the message.
- A text not sent yet, or a file picked for it, keeps the form open: nothing the user wrote is hidden.
- The form folds again when a message is sent. A chat with messages opens folded, a chat with none opens
  ready to write.
- The open form is as tall as its text: from three lines to about half of the window. A longer text
  scrolls inside.
- A drag of the top edge of the form sets its height by hand, up to all the height the messages
  have. The form keeps that height until the message is sent.
- Send first sends the files, then the message. The form shows how much of all the files has gone. It is locked
  then, and Cancel stands in place of Send: it stops the upload and gives the form back with its text and files.
- When the connection breaks, the form says so, and the upload goes on by itself once the connection is back. This
  holds while the page stays open, for up to a day, and the browser asks before the user leaves it. After a reload the
  files are picked and sent again.
- Only the files are sent again by themselves, never the message: it could arrive twice.
- Any other error, such as a full disk or a lost sign-in, stops the upload. The form says why, and keeps the text and
  the files.
- For a proposer the same form writes a proposal: it has no agents and no model. A reader has no
  form, and neither has a writer or a manager with no open agent: a line says why.
- The proposals of a chat stand under its messages. `Send…` on one puts its text and its files into
  the form of a user who may send it, and `Edit` puts the text of their own proposal into the form of
  its author. Cancel gives the form back, with the text the user had not sent. Who may send or change
  a proposal is in [users.md](users.md#proposals).
- A proposal another user wrote, changed or sent shows when the page is loaded again.

## The bar over the form

- The page of a chat has a bar over the form, always in view. It is about the chat as a whole: the form is about the next
  message.
- It holds the [side chats](#commands-and-side-chats) of the chat, the button `Finish` or `Reopen`, and the menu that the
  chat has in the list. Each user sees only what they may do.
- The menu in the bar also hides the files and the chats beside the page, and brings them back. For a reader and
  in the project chat it does only that. A page of a project with no bar has a button for it in the header.
- The menu in the bar of a side chat does the same, and [deletes the side chat](#commands-and-side-chats).

## Commands and side chats

- A command is a text that starts with `/<command>` in the form of a chat. It gives the user help while they work with the
  chat, and puts no message in it.
- `/ask`: an agent answers a question that came up while the user was reading the chat, such as `/ask how does Presence differ
  from Treble?`. The chat does not need the answer later. The agent reads the chat to understand the question, and answers in
  short from the chat, the files of the project, its own knowledge or the web. `/ask` with no question is refused.
- `/summary`: an agent tells in short what the chat is about. The text after it says what the summary must tell about,
  such as `/summary only the prices`.
- `/wrapup`: an agent proposes what to save from the chat to files, and which files to delete or move, before the user
  finishes the chat. It does not finish the chat. The text after it says what to look at, and is never the consent to a
  change. How the agent works then is in [agents-work.md](agents-work.md#wrapping-up-a-chat).
- `/wrapup` is refused while an agent writes in the chat: the text of the chat lacks that answer, and the agent may still
  change the files that `/wrapup` would propose about.
- The open form has a button `/` that lists the commands, each with what the agent tells. A pick writes the command into
  the form, before the text that is there. The user then adds to it, or runs it. Only `/ask` needs a text. The form of a
  new chat and the form of a proposal have no such button.
- While the text starts with a command, the button of the form says `Run`, and Enter runs it. Shift+Enter starts a new
  line.
- Any other text is a message, one with an unknown command such as `/sumary` too. The button then says `Send`, so the <!-- codespell:ignore sumary: the typo is the example -->
  user sees a typo before sending. A space before the `/` makes a message of a text that starts with a command. The
  text of a proposal that the form holds is always a message.
- A command is refused in a chat with no messages, with files added to it, and from a user who may not write to agents.
  The form says why, and keeps the text and the files.
- A command opens a side chat of the chat, its main chat. The agent picked in the form answers there, and the user goes
  on with it, such as "add the prices too". How it works there is in
  [agents-work.md](agents-work.md#side-chats).
- The user and the agent write in turn: a message is refused while the agent writes. A side chat takes no files and no
  proposals.
- What is said in a side chat is no message of the main chat: it is not in its text file, and no agent gets it there. It
  gives the main chat no mark, does not move it in the list, and does not reopen a finished one.
- The bar over the form of the main chat lists its side chats, behind a button with their count. The bar of a side chat
  leads back to the main chat.
- The way back leads to the place where the user was reading, with the messages and the talks of agents they had opened: by
  a link to the main chat, by the deletion of the side chat, or by the Back button of the browser. A link to one message
  leads to that message. The place is kept in the tab: from a side chat in a new tab the main chat opens at its end.
- The access is that of the main chat: [users.md](users.md#access-to-an-agent). While the main chat is in the trash its
  side chats are only read. It cannot go there while an agent writes in one of them.
- A writer or a manager deletes a side chat from the menu of its page, in the project chat only a manager. The agent need
  not be open to them: none starts. The app asks first, then opens the main chat.
- A deleted side chat is gone for good, with the record of its agent runs. It has no trash: nothing useful should be left
  only there. The files its agent changed stay, and so does their history, with the first line of a user's message in it.
  The session that the CLI of the agent keeps in its home folder stays too.
- The app does not delete a side chat while its agent writes there, or while the main chat is in the trash.
- The number of a deleted side chat is not given again, so an old link never opens another one.

## Dictation

- A user may say a message in place of typing it. voxo, a speech-to-text service, turns the sound into
  text, which shows in the message while the user speaks.
- The app reaches voxo by the address and the token of the table `voxo` in `config.toml`, which the admin
  writes on the voxo page of Admin or by hand. With no table there is no dictation.
- The open form has a microphone while voxo answers and has a speech model. The folded form has none.
- A dictation writes at the cursor of the message. While it listens the message takes no typing: the
  last phrase may still change.
- The microphone ends the dictation, and so does Send, which then sends the message.
- With several speech models the user picks one, and the browser keeps the pick for all chats. The app
  stores nothing of a dictation. While there is no pick, the microphone opens the models: none is the
  default.
- A dictation that fails tells why in the line over the form. What was said before stays in the message.
- A dictation belongs to no chat: any signed-in user may dictate. A proposal is dictated like a
  message.

## The list of chats

- The chats of a project are listed by what happened last: a message was sent, an answer ended, or a
  proposal was written. A chat with none of these stands by its creation.
- Each chat shows its number before its title, in the list and at the top of its page. So a user names a chat to an
  agent by it.
- For a manager the project chat stands over the list, apart, with its mark and its time, and no menu.
- A writer or a manager pins a chat from its menu, for the few chats the users work with for days. The
  pinned chats stand over the rest, under the project chat, each with a pin icon. Among themselves they
  are listed as the rest.
- A pin is the project's, not the user's: every user of the project sees the chat pinned. It stays until
  a writer or a manager unpins the chat, or the chat is finished or goes to the trash. A finished chat and
  a chat in the trash cannot be pinned.
- Each chat in the list shows how long ago that was. From a week on it shows the date, in UTC: the
  app does not know the time zone of the user.
- A chat has at most one mark in the list, the first of these that holds. `working`: an agent writes
  there now. `proposal`: a proposal waits there. `new`: an answer to the user ended there, and nobody
  has opened the chat since. `failed`: the same, and that answer failed or was stopped.
- The mark `proposal` stays when the chat is opened. It goes when the last proposal of the chat is
  sent, declined or deleted. More on proposals in [users.md](users.md#proposals).
- The mark of an ended answer goes when a chat page shows the answer: when the chat is opened, or at
  once when its page was open as the answer ended, in a hidden tab too. It also goes when the
  chat is finished or put in the trash.
- The mark is the chat's, not the user's: one user clears it for all. Only a writer or a manager
  clears it.
- The app keeps the unread chats in memory. A restart of the app forgets them, the answers it cut
  included. The mark `proposal` is read from the database, so a restart keeps it.
- The list on a page follows the agents every second while one works in the project. An agent
  started from another window while none worked shows when the page is loaded again.

## Finishing a chat

- A chat is finished when its matter is settled: the user learned what they wanted, or the result is in
  files. So the list shows what is still open.
- A writer or a manager finishes a chat and reopens it from its menu in the list or from the bar of its page. It is
  finished for every user of the project.
- To finish a chat starts no agent, saves nothing to files and deletes nothing. Agents still search the
  chat, and links to it work.
- The finished chats stand under the open ones, over the trash, folded away with their count. They are listed
  by what happened last, as the open ones. A page that shows a finished chat opens with them unfolded.
- A new message of a user or a new proposal in a finished chat makes it open again.
- A chat where an agent writes or a proposal waits cannot be finished: nobody would see the answer or the
  proposal.
- A chat that is finished loses its pin and the mark of an ended answer.
- A finished chat that goes to the trash and is taken back is still finished.

## The trash

- The trash is for a chat nobody needs: a test, or one that went wrong. A chat whose matter is settled is
  [finished](#finishing-a-chat) instead.
- A manager puts a chat in the trash and takes it back. Nothing of the chat is deleted.
- A chat in the trash is closed: its messages are read as before, and nobody writes there until it is
  taken back.
- Agents do not search it: the app moves its text file to a folder their search skips, and back when
  the chat is taken back. An agent reads it only when the user points to it. The one exception
  is the agent of [`/wrapup`](agents-work.md#wrapping-up-a-chat), which looks there for the names of files. An agent that
  read the chat before still remembers it. The folders are in [project-folder.md](project-folder.md).
- A chat where an agent writes cannot go to the trash, so no agent ever works there.
- A chat in the trash has no mark, with a proposal that waits there too: the user who put it there
  has dealt with it.
- The chats in the trash stand under the list, folded away with their count. Every user of the project
  sees them: a chat there still opens by its link.
- The trash cannot be emptied yet.

## Showing messages

- A message has two columns: its text at the right, and all that is about it at the left. The left column stays on the
  screen while a long message scrolls. On a narrow page it is a line over the text. Side chats look the same.
- A message of the user names who wrote it, by username, with the icon of a person. The message of a deleted user says
  `deleted user`.
- An answer names its agent, with the icon of a robot, and the model and effort it was written with. The name has the
  colour of the agent's kind: green for Claude, blue for Codex. The model shows by the name
  its CLI gives it now, such as `Opus 5.5`; a model the CLI no longer lists shows by its exact name.
- Under the model stand the agents it asked and the files that changed while it wrote. A click on `asked codex` opens the
  questions and the answers over the text. A click on `7 files changed` opens the names of the files under it; a list of
  up to three is open from the start. The pointer on a name shows its full path, and whether the file is new, changed or
  deleted.
- While an agent writes, the left column says for how long, or what the answer waits for, and has the button that stops it.
  The talk with the agents it asked is open until the answer ends.
- The chat shows the text of an agent as Markdown, with every line break kept and its raw HTML as
  text. A message of the user is shown as written.
- An old long message is folded to its first lines, so a long chat is quick to look through. The last two answers and the
  message before them always show whole, and so do short messages.
- The button under a folded message tells about how many lines are hidden. A click on the button or on the text shows
  all of the message, and `Fold` in the left column folds it again. It also unfolds when a search of the browser finds a
  text in it, or a link leads to it. When the user sends a message or opens the page again, old messages are folded.
  Only [the way back](#commands-and-side-chats) from a side chat, or by the Back button of the browser, keeps what was
  unfolded.
- An answer has [players for its sounds](project-folder.md#showing-files) once it has ended. Until then it is drawn anew
  every second, and a sound would stop. So an answer of an asked agent has them once the answer it stands under has
  ended.
- A table is as wide as its text needs, up to the width of the text around it. One that is still wider scrolls sideways
  by itself, and the page stays still.
- On a phone each row of a table of three columns or more is shown as a block: the first cell as its heading,
  then each other cell after the name of its column. A phone held sideways shows the table.

## Links

- A chat has a number in its project: 1 for the first chat, then the largest plus one; the project chat
  is 0. A message has a number in its chat, given the same way; every kind of message counts. Neither
  ever changes.
- A user points an agent to another chat with a link: `chats/<chat number>` for a chat,
  `chats/<chat number>#<message number>` for one message of it. It is the end of the address of the
  chat page.
- A link names the chat, not its file. So it holds when the chat goes to the trash or comes back, and
  when the project changes its folder name. It holds only inside its project.
- The menu of a chat copies the link to it, for all but a reader. A
  message of the user and an ended answer to the user have a button that copies the link to the message.
- The user pastes a link into a message or a proposal. The app does nothing with it: the agent finds the
  text file of the chat, as its rules tell it. A link to a chat in the trash is how a user points to it.
- An agent names another chat in its answer as a Markdown link, `[title](chats/<chat number>)`.
- A page shows a link as a link to the chat page: in a message of the user and in a proposal where it
  stands in the text, in an answer and in a file of the project where it is a Markdown link. The app
  looks up no chat: a link to a chat that is not there leads to a page that says so.
- A link to a message opens the chat at that message, which is marked.
- A path of a sound with a moment, such as `audio/gain.mp3#t=4.1`, is a link too in a message of the user and in a
  proposal. It opens the page of the sound at that moment. A space in the path is written as `%20`.
- In the text of a message, a link to a chat and a link to a file of the project each have an icon. A
  link to another site has none.
