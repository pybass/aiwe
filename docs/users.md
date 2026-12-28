# Users

How users and access behave in aiwe, in detail: the admin, the passwords, who may see and change a
project, who may write to an agent, and how a user who may write to none asks through another. How
agents work is in [agents-work.md](agents-work.md).

## Users and the admin

- While the app has no users, it asks to create the first one. That user is the admin, and the only
  one: nobody else becomes an admin, and the admin cannot be deleted.
- The admin creates the other users and deletes them. The admin also adds the agents, and opens each
  to the users who may write to it.
- The admin says which users may create projects. A user who may not works only in the projects other
  users open to them, such as a login for a shared tablet.
- A deleted user leaves their messages in the chats; their proposals go with them. The only manager
  of a project cannot be deleted: nobody could open that project to anyone after.

## Passwords

- A user changes their own password, with the current one. The admin sets the password of any user
  without it.
- A new password ends every session of the user.
- A sign-in holds for 30 days. After 5 wrong passwords in a row a username waits a minute, the right
  password included.

## Access to a project

- A project is open only to the users on its access list, each in one of four roles. Each role can
  do all that the role before it can, but only a proposer writes proposals.
  - **reader**: sees the chats, the files and the proposals, and changes nothing.
  - **proposer**: also creates chats, names a chat that has no title, writes proposals, and changes
    and deletes their own. It is the role for a user who asks agents through another user.
  - **writer**: writes to the agents open to them, sends and declines proposals, stops agents,
    renames, pins and finishes chats, sets the model of a chat, deletes files and side chats, and clears the
    marks of new and failed answers. Writes no proposal.
  - **manager**: also changes the access list, the title and the folder name of the project, its
    models and its default agent, and puts chats in the trash and takes them back. Only a manager
    writes in the [project chat](chats.md#the-project-chat).
- A user who creates a project is its manager.
- A manager opens the project to other users, in any role, and takes it back. Nobody changes their
  own role, so a project always keeps a manager.
- The admin has no access of their own: a project is open to the admin only when its list names them.
- To a user it is not open to, a project answers as if it did not exist.

## Access to an agent

- An agent is a CLI with the login of a subscription, and the terms of a subscription forbid giving
  the account to another person. So an agent is open only to the users the admin names, and only
  they write to it.
- The admin opens an agent to a user and closes it. The admin is a user like any other here: they
  write only to the agents open to them.
- A new agent is open to nobody, and a new user gets no agent.
- To send a message, a user needs to be a writer or a manager of the project, and an agent that is
  open to them. A message added to an answer that is being written is checked the same way, and so are a command and a
  message in a [side chat](chats.md#commands-and-side-chats).
- A writer or a manager with no open agent writes nothing in a chat.
- Reading is not using the subscription, so it is not checked. Every user of a project sees the
  answers, the steps and the talk of the agents there. An agent gets the messages of every user of a
  chat, as the text of the chat.
- An agent that answers a user asks another agent only when that agent is open to the user. With
  messages added to the answer, it must be open to every user who wrote one of them. A user deleted
  since has no agent.
- A question that is refused tells the agent why, and names only the agents it may ask.
- Stopping an agent, setting its model and naming the default agent of a project need only the role
  for it, with no open agent: they start no run.
- The admin names the agent that answers a user in [taskwe](agents-work.md#answering-in-taskwe): one open to
  that user. With none named, the chat of taskwe is closed to them. Closing the agent to the user takes the
  name away, and the admin names it again after a reopening.
- Closing an agent to a user does not stop an answer it writes for them, or one that
  [waits for it](agents-work.md#waiting-for-an-agent). Their next message is
  checked anew, and so is the next message added to that answer and the next question of its agent.

## Proposals

- A proposal is how a user who may write to no agent asks one. They write the message; a user who
  may write to the agent reads it and sends it as their own. A message a person reads and sends
  themselves is that person's use of their subscription.
- A proposer writes a proposal in a chat: a text, with files. A writer and a manager write none:
  they write to an agent themselves.
- No agent ever gets a proposal. It is not a message: it is not in the text file of the chat, and
  not in the record of any run.
- Its files are saved to the uploads at once, like the files of a message.
- Every user of the project sees the proposals of a chat.
- A writer or a manager with an open agent sends a proposal. They pick the agent and may change the
  text. The message is theirs: it keeps no link to the proposal, and the agent cannot tell who
  proposed.
- The message gets the files of the proposal that are still in the uploads, and the files the sender
  adds.
- A proposal that is sent is gone. A send that is refused leaves it. Of two users who send one
  proposal at the same moment, one succeeds.
- While a proposal waits, its author changes its text and deletes it; its files stay as they are.
  Once it is sent or declined it is gone: nothing tells its author.
- Any writer or manager declines a proposal. Its files stay in the uploads.
- A user sends each proposal by hand. The app never sends one by itself, and never several at once.
- In a chat in the trash the proposals are only read.
