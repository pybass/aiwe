// The script of the chat page, for the form that writes to an agent, or writes a proposal: that form has no agents.
// It runs where its tag stands, after the form. htmx posts the form and fetches the answers an agent still writes;
// this script does the rest: the focus of the folded form, a height of the message set by hand, the line of the
// agents, the commands, the files, which go before the form is posted, the lines that tell of a request that failed, the
// dictation, the unsent text, and a proposal the form holds.
{
  const form = document.querySelector(".compose");
  const pick = form.querySelector(".pick");  // the line of the agents; null in the form that writes a proposal

  // A text that starts with a command, such as `/summary`, runs it, and the button of the form then says so. Any other
  // text is a message, one with an unknown `/word` too.
  const commandPattern = new RegExp(`^/(${form.dataset.commands.replaceAll(" ", "|")})(?=\\s|$)`);
  // The command the text starts with; undefined for none. The text of a proposal the form holds is always a message.
  const command = () => form.elements.proposal_number.value ? undefined : form.text.value.match(commandPattern)?.[1];

  // A command picked in the list is written before the text of the message, in place of one that is there. The user then
  // adds to it or runs it. A form that runs no command has no list.
  const pickCommand = form.querySelector(".pick-command");
  document.querySelector(".commands")?.addEventListener("click", (event) => {
    const picked = event.target.closest("[data-command]");
    if (!picked) return;
    picked.parentElement.hidePopover();
    form.text.value = `/${picked.dataset.command} ${form.text.value.replace(commandPattern, "").trimStart()}`;
    form.text.dispatchEvent(new Event("input"));  // the unsent text is kept, and the button says what it does
    form.text.focus();
    form.text.setSelectionRange(form.text.value.length, form.text.value.length);
  });

  // Enter alone runs a command. In a message it starts a new line, as Shift+Enter does in both.
  form.text.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || event.repeat || event.isComposing || locked) return;
    if (!event.metaKey && !event.ctrlKey && (event.shiftKey || !command())) return;
    event.preventDefault();
    form.requestSubmit();
  });

  // The helpers: the agents that stand in the line after the picked one, which is told to work on the message together
  // with them.
  const helpers = () => [...form.querySelectorAll(".helper:not([hidden])")].map((part) => part.dataset.agent);

  // The command goes to an address of its own, with the text after it. A message with helpers ends with a line that
  // names them: the agent takes it as words of the user. The line is added to what is posted, not to the form, so a
  // message the server refused does not get it twice. A command takes no helpers: its agent asks no one. Neither does
  // a text of spaces alone: with the line the server would take it as a message.
  form.addEventListener("htmx:config:request", (event) => {
    const { request } = event.detail.ctx;
    if (command()) {
      request.action = `${form.dataset.commandUrl}/${command()}`;
      request.body.set("text", form.text.value.slice(command().length + 1).trim());
    } else if (helpers().length && form.text.value.trim()) {
      const names = new Intl.ListFormat("en").format(helpers());
      request.body.set("text", `${form.text.value.trimEnd()}\n\nWork on this together with ${names}.`);
    }
  });

  // A click on any part of the folded form starts a message. The list of the agents keeps the focus it got: a list
  // that loses it may close under the pointer.
  form.addEventListener("focusin", (event) => {
    if (form.contains(event.relatedTarget) || event.target === form.text || event.target.matches("select")) return;
    if (!form.text.value) form.text.focus();
  });

  // A press on the bar over the form leaves the focus where it is. Else the form would fold or open under the pointer, the
  // bar would move, and the click would be lost.
  document.addEventListener("mousedown", (event) => {
    if (event.target.closest(".chat-bar") && !event.target.closest("input")) event.preventDefault();
  });

  // A key that writes a character, pressed while no field has the focus, starts a message too: the message gets the
  // focus before the browser writes the character, so the character lands there. A space is left alone: it presses
  // a focused button.
  document.addEventListener("keydown", (event) => {
    if (event.key.length !== 1 || event.key === " " || event.ctrlKey || event.metaKey) return;
    if (!event.target.closest("input, textarea, select")) form.text.focus();
  });

  // A drag of the top edge of the form sets the height of the message, which then no longer follows its text. The
  // message grows only into the height the messages have, so the form never leaves the window. The style sheet
  // holds the least height.
  const grip = form.querySelector(".grip");
  grip.addEventListener("pointerdown", (event) => {
    if (event.button !== 0) return;
    const y = event.clientY;
    const height = form.text.offsetHeight;
    const most = height + document.querySelector(".messages").offsetHeight;
    const move = (moved) => {
      form.classList.add("sized");
      // Never under zero: the tag would refuse such a height and keep the one it had.
      form.text.style.height =`${Math.max(0, Math.min(most, height + y - moved.clientY))}px`;
    };
    grip.addEventListener("pointermove", move);
    grip.addEventListener("lostpointercapture", () => grip.removeEventListener("pointermove", move), { once: true });
    // The moves keep coming while the pointer is outside the window.
    grip.setPointerCapture(event.pointerId);
  });
  // The message keeps the focus through the drag, so the user goes on writing.
  grip.addEventListener("mousedown", (event) => event.preventDefault());

  // The line of the agents. The picked agent and each helper name what they write with, on a button that opens the
  // lists of that agent. The rows of the lists tell it for every agent, and come anew when a pick is saved. The plus
  // adds a helper, and the cross of a helper takes it back.
  if (pick) {
    const picked = form.elements.agent_name;
    const add = pick.querySelector(".add-helper");
    const offers = document.querySelector(".helper-offers");  // the agents the plus offers
    let listed = "";  // the agent whose lists the box of the models shows
    // The agents that may still help: not the picked one, and no helper yet.
    const free = () => [...pick.querySelectorAll(".helper[hidden]")].map((part) => part.dataset.agent).filter((name) => name !== picked.value);
    // Draw what follows from the picked agent, the helpers and the rows of the lists: called after any change of them.
    const show = () => {
      const used = (name) => document.querySelector(`.models [data-agent="${name}"]`)?.dataset.used ?? "";
      pick.querySelector(".held").textContent = used(picked.value);
      for (const part of pick.querySelectorAll(".helper")) part.querySelector(".held").textContent = used(part.dataset.agent);
      const left = free();
      for (const offer of offers.children) {
        offer.hidden = !left.includes(offer.dataset.agent);
        offer.querySelector("span").textContent = used(offer.dataset.agent);
      }
      add.hidden = !picked.value || !left.length;  // nobody helps while no agent is picked
      for (const row of document.querySelectorAll(".models .row")) row.hidden = row.dataset.agent !== listed;
    };
    // Make agent *name* a helper, or take it back.
    const help = (name, on) => {
      pick.querySelector(`.helper[data-agent="${name}"]`).hidden = !on;
      show();
    };
    show();
    // The picked agent is no helper of itself.
    picked.addEventListener("change", () => help(picked.value, false));
    pick.addEventListener("click", (event) => {
      const part = event.target.closest(".helper");
      const held = event.target.closest(".held");
      if (held) {
        // The box of the models opens over this button, with the lists of its agent. A box that is open for another
        // agent stays open: the click would close it.
        if (document.querySelector(".models").matches(":popover-open") && !held.classList.contains("opener")) event.preventDefault();
        for (const other of pick.querySelectorAll(".held")) other.classList.toggle("opener", other === held);
        listed = part ? part.dataset.agent : picked.value;
        show();
      }
      // The cross of a helper, and the plus when one agent is left to add: that one needs no list. The pressed button
      // is gone from the line then, so the message takes the focus: with no focus an empty form folds.
      const left = free();
      if (event.target.closest(".drop-helper")) {
        help(part.dataset.agent, false);
        form.text.focus();
      } else if (event.target.closest(".add-helper") && left.length === 1) {
        event.preventDefault();
        help(left[0], true);
        form.text.focus();
      }
    });
    offers.addEventListener("click", (event) => {
      const offer = event.target.closest("[data-agent]");
      if (!offer) return;
      offers.hidePopover();
      help(offer.dataset.agent, true);
      form.text.focus();  // the plus may be gone from the line
    });
    // The helpers hold for one message: one that is accepted leaves none.
    form.addEventListener("htmx:after:request", (event) => {
      if (event.detail.ctx.response.status >= 400) return;
      for (const part of pick.querySelectorAll(".helper")) part.hidden = true;
      show();
    });
    document.addEventListener("htmx:after:swap", (event) => {
      // For an element that replaced itself htmx fires on the first node of the answer. That may be the text of a line
      // break, which has no `closest`.
      if (event.target.closest?.(".models")) show();
    });
    // On the page of a new chat the lists are fields of this form: a pick is not saved, it goes with the first
    // message. So no row comes anew, and the row of a changed list is given its pick here. `model_setting.js` has
    // set the effort list by now.
    document.querySelector(".models").addEventListener("change", (event) => {
      if (event.target.form !== form) return;
      const row = event.target.closest(".row");
      const model = row.querySelector(".model");
      const effort = row.querySelector(".effort");
      row.dataset.default ??= row.dataset.used;  // nothing was picked yet: the row named the default
      row.dataset.used = model.value
        ? [model.selectedOptions[0].text, effort.disabled ? "" : effort.value].filter(Boolean).join(" · ")
        : row.dataset.default;
      show();
    });
  }

  // While the message or its files are on their way the form is locked: what the user changed then would be wiped when
  // the message is accepted.
  let locked = false;
  const lock = (on) => {
    locked = on;
    form.text.readOnly = on;
    form.querySelector(".primary").disabled = on;
    for (const part of form.querySelectorAll(".from, .files, .pick, .speech, .pick-command, .attach")) part.inert = on;
  };
  form.addEventListener("htmx:before:request", () => lock(true));
  form.addEventListener("htmx:finally:request", () => lock(false));

  // The files to send: picked, pasted into the message, or dropped on the page. They are kept here: a pick in the file
  // window replaces the files the field had before.
  const fileField = form.querySelector("input[type=file]");
  const fileList = form.querySelector(".files");
  let files = [];
  let kept = [];  // the names of the files of the proposal the form sends: they go with it, and none is taken back
  // Make *next* the files to send and list them under the message, each with the button that takes it back. The files
  // of a held proposal stand before them.
  const setFiles = (next) => {
    files = next;
    const keptItems = kept.map((name) => Object.assign(document.createElement("li"), { className: "kept", textContent: name }));
    fileList.replaceChildren(...keptItems, ...files.map((file, index) => {
      const item = document.createElement("li");
      const remove = document.createElement("button");
      remove.type = "button";
      remove.textContent = "×";
      remove.ariaLabel = `Remove ${file.name}`;
      remove.addEventListener("click", () => setFiles(files.filter((_, i) => i !== index)));
      item.append(file.name, remove);
      return item;
    }));
  };
  // An edit of a proposal changes its text alone, so that form takes no file.
  const addFiles = (added) => {
    if (!locked && (pick || !form.elements.proposal_number.value)) setFiles([...files, ...added]);
  };
  form.querySelector(".attach").addEventListener("click", () => fileField.click());
  fileField.addEventListener("change", () => {
    addFiles(fileField.files);
    fileField.value = "";  // so that a pick of the same file is a change again
  });
  // Only when nothing comes as text: text copied in an office app also brings a picture of itself.
  form.text.addEventListener("paste", (event) => {
    if (!event.clipboardData.files.length || event.clipboardData.getData("text/plain")) return;
    event.preventDefault();
    addFiles(event.clipboardData.files);
  });
  // A file dropped anywhere on the page is taken: outside the form the browser would open it in place of the chat.
  // A drag of text goes on as the browser does it.
  document.addEventListener("dragover", (event) => {
    if (!event.dataTransfer.types.includes("Files")) return;
    event.preventDefault();
    if (!locked) form.classList.add("drop");
  });
  document.addEventListener("dragleave", (event) => {
    if (!event.relatedTarget) form.classList.remove("drop");  // null once the drag has left the window
  });
  document.addEventListener("drop", (event) => {
    if (!event.dataTransfer.types.includes("Files")) return;
    event.preventDefault();
    form.classList.remove("drop");
    // A dropped folder comes as a file that cannot be read.
    const dropped = [...event.dataTransfer.items].filter((item) => item.kind === "file" && !item.webkitGetAsEntry()?.isDirectory);
    addFiles(dropped.map((item) => item.getAsFile()));
  });

  // The lines over the form. One tells that the page cannot reach the server or that the sign-in is gone, so the page
  // may be old; the first request that gets through hides it. The other gives the server's reason for a refusal.
  const lostLines = document.querySelectorAll("[data-lost]");
  const refused = document.querySelector(".refused");
  let upload = null;  // the AbortController of the upload that goes now; null = none does
  // Show the line for *why*, "offline" or "login"; hide them all for "". While files go, "offline" says that they wait.
  const lost = (why) => {
    const shown = why === "offline" && upload ? "upload" : why;
    for (const line of lostLines) line.hidden = line.dataset.lost !== shown;
  };
  // No answer came at all.
  document.addEventListener("htmx:error", (event) => {
    if (!event.detail.ctx?.response) lost("offline");
  });
  document.addEventListener("htmx:response:error", (event) => {
    const { ctx } = event.detail;
    if (ctx.response.status === 401) lost("login");
    else if (event.target.hasAttribute("hx-get")) lost("offline");  // an answer that fetches itself, not an action of the user
    else {
      // The menu of a chat and the bar over the form post too, such as to finish the chat.
      const what = event.target.closest(".models") ? "Not saved" : event.target.closest(".menu, .chat-bar") ? "Not done"
        : event.target === form && command() ? "Not run" : "Not sent";
      refused.textContent = `${what}: ${ctx.text}`;
      refused.hidden = false;
    }
  });

  // A dictation: the microphone of the form starts it and stops it. The page script of voxo sends the sound to the
  // app, which passes it to voxo, and gets the text back. The form has no microphone while voxo offers no model.
  const mic = form.querySelector(".mic");
  if (mic) {
    const which = form.querySelector(".which");  // opens the speech models; null with one model: nothing to pick
    const models = document.querySelector(".speech-models");
    const placeholder = form.text.placeholder;
    // The browser keeps the picked model, one for all chats.
    for (const radio of models.querySelectorAll("input")) {
      radio.checked = !which || radio.value === localStorage.getItem("speech-model");
    }
    const picked = () => models.querySelector(":checked")?.value;
    // Name the microphone by what a click on it does, and by the model in use.
    const name = (action) => {
      mic.ariaLabel = mic.title = picked() ? `${action} (${picked()})` : action;
    };
    name("Dictate");

    let stop = null;  // ends the dictation that listens; null = none does

    // Leave the dictation: the message takes typing again.
    const end = () => {
      stop = null;
      form.classList.remove("listening");
      form.text.readOnly = false;
      form.text.placeholder = placeholder;
      mic.classList.remove("on");
      mic.disabled = false;
      if (which) which.disabled = false;
      if (pickCommand) pickCommand.inert = false;
      name("Dictate");
    };
    // Leave a dictation that failed, and tell why in the line over the form.
    const fail = (how, error) => {
      end();
      refused.textContent = `Dictation ${how}: ${error.message.replace(/^\d+ /, "")}`;  // voxo's script puts the HTTP code first
      refused.hidden = false;
    };

    // Start a dictation at the cursor of the message. Until it ends the message takes no typing: the last phrase
    // still changes.
    const start = async () => {
      const before = form.text.value.slice(0, form.text.selectionStart).trimEnd();
      const after = form.text.value.slice(form.text.selectionEnd).trimStart();
      let done = "";  // the phrases that ended
      form.classList.add("listening");
      form.text.readOnly = true;
      form.text.placeholder = "Listening…";
      form.text.focus();
      mic.disabled = true;
      if (which) which.disabled = true;
      if (pickCommand) pickCommand.inert = true;
      refused.hidden = true;
      try {
        const { dictate } = await import("/voxo.js");
        stop = await dictate({
          params: { model: picked() },
          onAnswer({ ended, current }) {
            done = [done, ...ended].filter(Boolean).join(" ");
            const said = [before, done, current].filter(Boolean).join(" ");
            form.text.value = [said, after].filter(Boolean).join(" ");
            form.text.setSelectionRange(said.length, said.length);
            if (!after) form.text.scrollTop = form.text.scrollHeight;
            form.text.dispatchEvent(new Event("input"));  // the unsent text is kept
          },
          onError: (error) => fail("stopped", error),
        });
      } catch (error) {
        fail("did not start", error);
        return;
      }
      mic.disabled = false;
      mic.classList.add("on");
      name("Stop dictating");
    };
    // Free the microphone and wait for the last words. Gives false when the dictation failed meanwhile.
    const finish = async () => {
      mic.disabled = true;
      mic.classList.remove("on");
      await stop();
      if (!stop) return false;
      end();
      return true;
    };

    mic.addEventListener("click", async () => {
      if (stop) {
        await finish();
        form.text.focus();
      } else if (picked()) start();
      else models.showPopover();  // no model is the default: the first dictation waits for a pick
    });
    models.addEventListener("change", () => {
      localStorage.setItem("speech-model", picked());
      name("Dictate");
      models.hidePopover();
      form.text.focus();
    });
    // Send ends the dictation first, then sends the message with its last words. Caught on the way down, before
    // htmx posts the form. While the dictation starts or ends, Send does nothing.
    document.addEventListener("submit", (event) => {
      if (event.target !== form || !form.classList.contains("listening")) return;
      event.preventDefault();
      event.stopPropagation();
      if (!mic.disabled) finish().then((whole) => whole && form.requestSubmit());
    }, true);
  }

  // A command the form cannot run is refused here, before its files go. Caught on the way down, before htmx posts the form,
  // and after a dictation that the submit ends first.
  document.addEventListener("submit", (event) => {
    if (event.target !== form || event.defaultPrevented || !command()) return;
    const why = form.dataset.noCommand ?? (files.length ? "a command takes no files" : "");
    if (!why) return;
    event.preventDefault();
    event.stopPropagation();
    refused.textContent = `Not run: ${why}`;
    refused.hidden = false;
  }, true);

  // The upload. Send first sends the files, in small parts, each in a request of its own: a proxy in front of the app
  // limits the size and the time of a request. Then it posts the form, which names the files in `upload`.
  const uploadField = form.elements.upload;

  // Post *part*, the bytes of a part, to *url*, and give the request once it ended; its `status` is 0 when no answer
  // came. *onSent* gets the bytes sent so far. XMLHttpRequest, not fetch: only it tells them.
  const postPart = (url, part, signal, onSent) => new Promise((resolve) => {
    const request = new XMLHttpRequest();
    // A connection may die without an error. A slow one is no reason to stop, so the limit is on the time in which
    // nothing moves, not on the whole request. It is long: a browser may count a whole part as sent while a slow line
    // still carries it.
    let timer;
    const wait = () => {
      clearTimeout(timer);
      timer = setTimeout(() => request.abort(), 120_000);
    };
    const abort = () => request.abort();
    signal.addEventListener("abort", abort);
    request.upload.addEventListener("progress", (event) => {
      wait();
      onSent(event.loaded);
    });
    request.addEventListener("loadend", () => {
      clearTimeout(timer);
      signal.removeEventListener("abort", abort);
      resolve(request);
    });
    request.open("POST", url);
    request.setRequestHeader("Content-Type", "application/octet-stream");
    // Without a sign-in the app then answers 401, and so does Cloudflare Access by the second header. Each would else
    // redirect to its sign-in page.
    request.setRequestHeader("HX-Request", "true");
    request.setRequestHeader("X-Requested-With", "XMLHttpRequest");
    wait();
    request.send(part);
  });

  // Send every file as upload *uploadId*, part by part. A part that got no answer is sent again until it gets one, for a
  // day at most: by then the server may have deleted the upload.
  // Throws when *signal* aborts, and an Error with the reason, and the `status` of the answer, for a part that is refused.
  const sendParts = async (uploadId, signal) => {
    const partSize = 8 * 1024 * 1024;
    const total = files.reduce((sum, file) => sum + file.size, 0);
    // One unit for both numbers, so they compare at a glance.
    const [unit, digits, unitName] = total >= 1e9 ? [1e9, 1, "GB"] : total >= 1e6 ? [1e6, 0, "MB"] : [1e3, 0, "kB"];
    const bar = form.querySelector("progress");
    bar.max = total || 1;
    const show = (sent) => {
      bar.value = sent;
      form.querySelector(".size").textContent = `${(sent / unit).toFixed(digits)} of ${(total / unit).toFixed(digits)} ${unitName}`;
    };
    let sent = 0;  // the bytes of the parts the server has
    show(sent);
    for (const [index, file] of files.entries()) {
      // An empty file has one part too, an empty one: it makes the file.
      for (let offset = 0; offset === 0 || offset < file.size; offset += partSize) {
        // Read here: to the request a file that is gone from the disk looks like a lost connection.
        const part = await file.slice(offset, offset + partSize).arrayBuffer().catch(() => {
          throw new Error(`${file.name} changed or is gone: add it again`);
        });
        const url = `${form.dataset.uploads}/${uploadId}/files/${index + 1}?offset=${offset}`;
        const start = Date.now();
        while (true) {
          signal.throwIfAborted();
          const request = await postPart(url, part, signal, (loaded) => show(sent + loaded));
          signal.throwIfAborted();
          if (request.status === 204) break;
          // 502 and above come from a proxy that does not reach the app, as while the app restarts.
          if (request.status !== 0 && request.status < 502) {
            throw Object.assign(new Error(request.responseText), { status: request.status });
          }
          if (Date.now() - start > 24 * 60 * 60 * 1000) throw new Error("no connection to the server for a day");
          lost("offline");
          show(sent);
          await new Promise((resolve) => {
            setTimeout(resolve, 3000);
            signal.addEventListener("abort", resolve, { once: true });
          });
        }
        lost("");
        sent += part.byteLength;
        show(sent);
      }
    }
  };

  // Delete what the server has of an upload whose message does not come. When this fails, a later upload deletes it.
  const discard = (uploadId) => fetch(`/uploads/${uploadId}/delete`, { method: "POST" }).catch(() => {});

  // Send the files, then post the form. An upload that fails or is cancelled gives the form back as it was.
  const sendFiles = async () => {
    const uploadId = crypto.randomUUID();
    upload = new AbortController();
    const { signal } = upload;
    lock(true);
    refused.hidden = true;
    form.classList.add("uploading");
    let failure = null;
    try {
      await sendParts(uploadId, signal);
    } catch (error) {
      failure = error;
    }
    upload = null;
    form.classList.remove("uploading");
    if (!failure) {
      uploadField.value = JSON.stringify({ upload_id: uploadId, files: files.map(({ name, size }) => ({ name, size })) });
      form.requestSubmit();
      return;
    }
    lock(false);
    lost(failure.status === 401 ? "login" : "");
    discard(uploadId);
    if (signal.aborted) form.text.focus();
    else if (failure.status !== 401) {
      refused.textContent = `Not sent: ${failure.message}`;
      refused.hidden = false;
    }
  };
  // Caught on the way down, before htmx posts the form, and after a dictation that Send ends first.
  document.addEventListener("submit", (event) => {
    if (event.target !== form || event.defaultPrevented || uploadField.value || !files.length) return;
    event.preventDefault();
    event.stopPropagation();
    if (!locked) sendFiles();
  }, true);
  form.querySelector(".cancel").addEventListener("click", () => upload?.abort());
  // The files of a message that was not accepted stay in the form, and go again with the next Send.
  form.addEventListener("htmx:finally:request", (event) => {
    if (uploadField.value && !(event.detail.ctx.response?.status < 400)) discard(JSON.parse(uploadField.value).upload_id);
    uploadField.value = "";
  });
  window.addEventListener("beforeunload", (event) => {
    if (upload) event.preventDefault();  // the browser asks the user whether to leave
  });

  // The text not sent yet is kept in the browser, one for each chat, so it is there again after another page. The
  // text of a proposal the form holds is not kept: it is no text of the user's own.
  const draftKey = `draft:${location.pathname}`;
  form.text.value = localStorage.getItem(draftKey) ?? "";
  form.text.addEventListener("input", () => {
    if (!form.elements.proposal_number.value) localStorage.setItem(draftKey, form.text.value);
    showButtons();
  });

  // A proposal in the form. `Send…` on a proposal puts it there for a user who may send it, and `Edit` for its
  // author: the form then posts the number of the proposal with its text. Cancel gives the form back.
  const send = form.querySelector(".primary");
  const sendText = send.textContent;
  // Name what the button of the form does with the text, and show the hint for a command. Called after every change of the
  // text. The text of a held proposal is always a message, so no command is picked for it.
  const showButtons = () => {
    const holding = form.elements.proposal_number.value;
    send.textContent = command() ? "Run" : holding ? send.dataset.holding : sendText;
    const hint = form.querySelector(".hint");
    hint.hidden = !pickCommand || !command();
    if (!hint.hidden) hint.textContent = document.querySelector(`.commands [data-command="${command()}"]`).dataset.hint;
    if (pickCommand) pickCommand.disabled = Boolean(holding);
  };
  showButtons();
  // Put *proposal*, an item of the list of proposals, into the form. With null the form lets go of the one it holds
  // and shows the unsent text again.
  const hold = (proposal) => {
    document.querySelector(".proposal.picked")?.classList.remove("picked");
    proposal?.classList.add("picked");
    form.classList.toggle("holding", Boolean(proposal));
    form.elements.proposal_number.value = proposal?.dataset.proposal ?? "";
    form.text.value = proposal ? proposal.querySelector(".text").textContent : localStorage.getItem(draftKey) ?? "";
    showButtons();
    // Whose proposal it is; the form of its author does not name them.
    form.querySelector(".from b")?.replaceChildren(proposal?.querySelector("b").textContent ?? "");
    // A sent proposal takes its files along, and the user may add more. An edit changes the text alone. A link in the
    // text is no file.
    kept = proposal && pick ? [...proposal.querySelectorAll(":scope > div:not(.text) > a")].map((link) => link.textContent) : [];
    setFiles(proposal && !pick ? [] : files);
    if (proposal) form.text.focus();
  };
  // On the box of the list: the list in it comes anew with every message.
  document.querySelector(".messages").addEventListener("click", (event) => {
    if (event.target.closest(".take") && !locked) hold(event.target.closest(".proposal"));
  });
  form.querySelector(".from button").addEventListener("click", () => hold(null));

  document.addEventListener("htmx:after:request", (event) => {
    if (event.detail.ctx.response.status >= 400) return;
    if (!upload) lost("");  // while files go, only a part that got through tells that the upload goes on
    if (event.target.closest(".models, .menu, .chat-bar form")) refused.hidden = true;  // it is saved or done: the line of an earlier refusal goes
    if (event.target !== form) return;
    // The message is accepted, and the list that comes back holds it: the form starts anew, on the same agent and as
    // tall as its text. It gives up the focus, so it folds and the answer gets its height. After a proposal the
    // unsent text is back.
    const ran = command();
    refused.hidden = true;
    form.classList.remove("sized");
    form.text.style.height = "";
    if (form.elements.proposal_number.value) hold(null);
    else {
      form.text.value = "";
      localStorage.removeItem(draftKey);
      showButtons();
    }
    setFiles([]);
    // To the end of the chat: the box is reversed. A command leaves the user where they read: they come back there from
    // the side chat.
    if (!ran) document.querySelector(".messages").scrollTop = 0;
    if (form.contains(document.activeElement)) document.activeElement.blur();
  });
}
