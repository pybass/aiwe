# Scenarios

What people do in aiwe, as short cases. Each case says what the user wants, not how the app does it.
A design must make every case here possible. Cases that are not agreed yet are under "Open".

## Chat with several agents

The cases use three agents:

- **Claude** and **Codex**: CLI agents. They see the project folder and change its files.
- **Scout**: a made-up API agent, good at finding fresh facts on the web. Like every API agent, it
  does not see the project folder, and the user cannot pick it.

### The user asks agents

1. **One agent.** "Claude, plan the meals for the week."
2. **Two answers.** "Claude, which boiler should we buy? Ask Codex the same." Codex does not see
   Claude's answer. Its own answer stays in the folded talk, as written.

### The user asks one agent about the work of another

3. **Check.** "Codex, check Claude's plan."
4. **Merge.** "Claude, merge both answers into one."
5. **Go on with one agent.** After two answers the user talks only with Codex. When Claude is asked
   again, it first learns what it missed.
6. **Save to files.** Claude got the prices from Scout. "Claude, save these prices to `prices.md`."

### The user tells agents to talk to each other

7. **Ask another agent.** "Claude, get the prices from Scout and make a table." Claude writes the
   question itself, gives Scout the parts of the files it needs, and goes on with the answer.
8. **Work and check, in a loop.** "Claude, write the plan. Let Codex check it, until Codex has no
   more remarks." Only one of them changes files.
9. **Debate.** "Claude, discuss this with Codex and give me one answer."
10. **Alone first, then compare.** "Claude, answer, and ask Codex the same without showing your
    answer. Then compare the two and sum up."
11. **Together, the agents decide how.** "Which boiler should we buy?", to Claude together with Codex.
    The user does not say how they work, and does not type the request each time. Claude decides
    how the two work, and says so in its answer.

### While agents work

12. **The user steps in.** Agents are talking to each other. The user stops them, then writes a
    remark as a new message.
13. **Another agent, same chat.** One agent works for a long time. The user asks another one in the
    same chat: "Codex, meanwhile tell me..."
14. **The user adds to the task.** Claude works for a long time. The user writes to it again:
    "Claude, also count the cost." Claude does not start over: it takes the message into the
    answer it writes.

### Open

15. **An agent calls another on its own.** Nobody told it to. Today
    [agents-work.md](agents-work.md#asking-another-agent) forbids it: the picked agent asks others
    only when the user's words tell it to.

## Files

16. **The user sends a file.** The user picks a photo of a bill and writes: "Claude, add this bill
    to the table." Claude reads the file.
17. **A file nobody needs.** A kid sent five photos with a proposal, two of them by mistake. The
    parent deletes the two, then sends the proposal.

18. **Listen and compare.** The music project has short sounds of a guitar. The user opens a chapter and plays them
    there, one after another. At 4 seconds something buzzes. The user copies the link to this moment: "Claude, what
    buzzes at `audio/gain.mp3#t=4.1`?"

## Sharing a project

19. **Read together.** A user opens the project with health notes to another user, to read. That
    user sees its chats and files, and cannot write there.
20. **Work together.** A user opens the trips project to another user as a writer. Both write to
    agents there. Only the first user changes who may open the project.
21. **A shared tablet.** The admin makes a user for the tablet, who may not create projects. Two
    projects are opened to it, to read. The kids read them and can change nothing.
22. **Take it back.** A manager of the project removes another user from it. That user no
    longer sees it.

## Chats

23. **A chat nobody needs.** A chat was only a test, or the agent went wrong there. A manager of the
    project puts it in the trash: it leaves the list, and agents no longer read it. The manager can
    take it back.
24. **Point to another chat.** In a new chat the user pastes a link: "We chose the boiler in
    `chats/12`. Claude, find the prices there." Claude reads that chat. The user clicks the link to
    open it.
25. **Point to one message.** The user copies the link to one answer: "Claude, save the table from
    `chats/12#345` to a file." Claude reads that answer, not the whole chat.
26. **Work on the project itself.** A manager of the trips project opens the Project chat, the chat of
    the project itself: "Claude, add a rule: give prices in euros." The request does not land in a chat about hotels.
27. **Keep a chat at hand.** The music project has 30 chats. For weeks the user works in two of them,
    about a new guitar and about its sound. The user pins both. They stay at the top of the list for
    everyone in the project, and new chats go below them.
28. **A settled matter.** The user asked which guitar strings to buy, and now knows. They press Finish, and
    the chat leaves the list of open chats. A month later they write there again, and the chat is open again.

29. **What was this chat about?** The boiler chat is long, and the user forgot most of it. They write
    `/summary only the prices` there. An agent answers apart from the chat, so the chat stays about boilers. The user
    goes on there: "Add what we decided, and save it to `boiler.md`."
30. **Nothing lost, nothing left over.** The boiler is bought, and the user is about to finish the chat. They write
    `/wrapup` there. An agent proposes: 1, save the model and the date of the service to `boiler.md`; 2, delete three old
    drafts. The user answers: "1 and 2, but keep the newest of the three." The agent does that and shows what it wrote.

31. **A question on the way.** The user reads a long chat about the sound of a guitar and wonders: "How does Presence differ
    from Treble?" The chat does not need the answer. They write `/ask` with the question there. An agent answers apart from
    the chat. The user asks once more, goes back, and reads on from the same place.

## Rules for agents

32. **A rule for all projects.** The admin writes in the system project: "Claude, add a rule for all
    projects: answer in Russian." From then on every agent follows it in every project.
33. **A rule for one project.** A user writes in the recipes project: "Claude, add a rule: give
    weights in grams." From then on every agent follows it in that project.

## Agents and subscriptions

34. **An agent for its owner.** One user pays for Claude, another for Codex. The admin opens Claude
    to the first user and Codex to the second. Each writes only to their own agent. Both read all
    the answers.
35. **Ask through another user.** A kid has no subscription. In the homework project the kid writes
    a proposal: "Explain fractions with pizza." A parent reads it and sends it to Claude as their
    own message. The kid reads the answer.
36. **Change before sending.** The parent makes the proposal clearer first, then sends it.
37. **Decline.** The parent does not want to send a proposal. They decline it, and it is gone.

## Projects

38. **A new title.** The project `italy-2026` grew into all the trips of the family. The user gives it
    the title "Trips" and changes its folder name to `trips`. The files and the chats stay, and the agents
    remember their work.

## taskwe

39. **A task by voice.** In taskwe, the task manager of the family, a user says: "Remind me to buy milk on
    Friday." Their agent saves a draft of the task. "No, on Saturday." The agent corrects the draft. It sees
    the tasks this user may see, and nothing of the projects in aiwe.
