// The script of the chat page, for the form that writes to an agent, or writes a proposal: that form has no agents.
// It runs where its tag stands, after the form. htmx posts the form and fetches the answers an agent still writes;
// this script does the rest: the focus of the folded form, a height of the message set by hand, the model on its
// button, the files, the lines that tell of a request that failed, the dictation, the unsent text, and a proposal the
// form holds.
{
  const form = document.querySelector(".compose");
  const pick = form.querySelector(".pick");  // the agents; null in the form that writes a proposal

  form.text.addEventListener("keydown", (event) => {
    if ((event.metaKey || event.ctrlKey) && event.key === "Enter" && !event.repeat) form.requestSubmit();
  });

  // A click on any part of the folded form starts a message.
  form.addEventListener("focusin", (event) => {
    if (!form.contains(event.relatedTarget) && event.target !== form.text && !form.text.value) form.text.focus();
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

  // The button of the form names what the picked agent writes with. The rows of the lists it opens tell it for
  // every agent, and come anew when a pick is saved.
  if (pick) {
    const held = form.querySelector(".held");
    const showHeld = () => {
      held.textContent = document.querySelector(`.models [data-agent="${form.elements.agent_name.value}"]`).dataset.used;
    };
    pick.addEventListener("change", showHeld);
    document.addEventListener("htmx:after:swap", (event) => {
      if (event.target.closest(".models")) showHeld();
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
      showHeld();
    });
  }

  // The files to send: picked, pasted into the message, or dropped on the page. They are kept here and written to the
  // file field, so they go with the form; a pick in the file window alone would replace the files picked before.
  const fileField = form.elements.files;
  const fileList = form.querySelector(".files");
  let files = [];
  let kept = [];  // the names of the files of the proposal the form sends: they go with it, and none is taken back
  // Write *next* to the file field and list them under the message, each with the button that takes it back. The
  // files of a held proposal stand before them.
  const setFiles = (next) => {
    files = next;
    const transfer = new DataTransfer();  // the only way to make the list a file field takes
    for (const file of files) transfer.items.add(file);
    fileField.files = transfer.files;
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
  form.querySelector(".attach").addEventListener("click", () => fileField.click());
  fileField.addEventListener("change", () => setFiles([...files, ...fileField.files]));
  // Only when nothing comes as text: text copied in an office app also brings a picture of itself.
  form.text.addEventListener("paste", (event) => {
    if (!event.clipboardData.files.length || event.clipboardData.getData("text/plain")) return;
    event.preventDefault();
    setFiles([...files, ...event.clipboardData.files]);
  });
  // A file dropped anywhere on the page is taken: outside the form the browser would open it in place of the chat.
  // A drag of text goes on as the browser does it.
  document.addEventListener("dragover", (event) => {
    if (!event.dataTransfer.types.includes("Files")) return;
    event.preventDefault();
    form.classList.add("drop");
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
    setFiles([...files, ...dropped.map((item) => item.getAsFile())]);
  });

  // While the message is on its way the form is locked: a text written then would be wiped when it is accepted.
  const lock = (locked) => {
    form.text.readOnly = locked;
    form.querySelector(".primary").disabled = locked;
  };
  form.addEventListener("htmx:before:request", () => lock(true));
  form.addEventListener("htmx:finally:request", () => lock(false));

  // The lines over the form. One tells that the page cannot reach the server or that the sign-in is gone, so the page
  // may be old; the first request that gets through hides it. The other gives the server's reason for a refusal.
  const lostLines = document.querySelectorAll("[data-lost]");
  const refused = document.querySelector(".refused");
  // Show the line for *why*, "offline" or "login"; hide both for "".
  const lost = (why) => {
    for (const line of lostLines) line.hidden = line.dataset.lost !== why;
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
      // The menu of a chat in the list posts too, such as to finish the chat.
      const what = event.target.closest(".models") ? "Not saved" : event.target.closest(".menu") ? "Not done" : "Not sent";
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

  // The text not sent yet is kept in the browser, one for each chat, so it is there again after another page. The
  // text of a proposal the form holds is not kept: it is no text of the user's own.
  const draftKey = `draft:${location.pathname}`;
  form.text.value = localStorage.getItem(draftKey) ?? "";
  form.text.addEventListener("input", () => {
    if (!form.elements.proposal_number.value) localStorage.setItem(draftKey, form.text.value);
  });

  // A proposal in the form. `Send…` on a proposal puts it there for a user who may send it, and `Edit` for its
  // author: the form then posts the number of the proposal with its text. Cancel gives the form back.
  const send = form.querySelector(".primary");
  const sendText = send.textContent;
  // Put *proposal*, an item of the list of proposals, into the form. With null the form lets go of the one it holds
  // and shows the unsent text again.
  const hold = (proposal) => {
    document.querySelector(".proposal.picked")?.classList.remove("picked");
    proposal?.classList.add("picked");
    form.classList.toggle("holding", Boolean(proposal));
    form.elements.proposal_number.value = proposal?.dataset.proposal ?? "";
    form.text.value = proposal ? proposal.querySelector(".text").textContent : localStorage.getItem(draftKey) ?? "";
    send.textContent = proposal ? send.dataset.holding : sendText;
    // Whose proposal it is; the form of its author does not name them.
    form.querySelector(".from b")?.replaceChildren(proposal?.querySelector("b").textContent ?? "");
    // A sent proposal takes its files along, and the user may add more. An edit changes the text alone. A link to a
    // chat in the text is no file.
    kept = proposal && pick ? [...proposal.querySelectorAll("a:not(.chat-link)")].map((link) => link.textContent) : [];
    setFiles(proposal && !pick ? [] : files);
    if (proposal) form.text.focus();
  };
  // On the box of the list: the list in it comes anew with every message.
  document.querySelector(".messages").addEventListener("click", (event) => {
    if (event.target.closest(".take")) hold(event.target.closest(".proposal"));
  });
  form.querySelector(".from button").addEventListener("click", () => hold(null));

  document.addEventListener("htmx:after:request", (event) => {
    if (event.detail.ctx.response.status >= 400) return;
    lost("");
    if (event.target.closest(".models, .menu")) refused.hidden = true;  // it is saved or done: the line of an earlier refusal goes
    if (event.target !== form) return;
    // The message is accepted, and the list that comes back holds it: the form starts anew, on the same agent and as
    // tall as its text. It gives up the focus, so it folds and the answer gets its height. After a proposal the
    // unsent text is back.
    refused.hidden = true;
    form.classList.remove("sized");
    form.text.style.height = "";
    if (form.elements.proposal_number.value) hold(null);
    else {
      form.text.value = "";
      localStorage.removeItem(draftKey);
    }
    setFiles([]);
    document.querySelector(".messages").scrollTop = 0;  // the end of the chat: the box is reversed
    if (form.contains(document.activeElement)) document.activeElement.blur();
  });
}
