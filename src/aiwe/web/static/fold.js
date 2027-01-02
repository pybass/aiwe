// The script that folds the old long messages of a chat to their first lines, and opens what a button in the left column of a
// message names. It runs where its tag stands, after the messages. The style sheet says how much of a folded message shows.
{
  const box = document.querySelector(".messages");
  const textOf = (message) => message.querySelector(":scope > .body > :is(.text, .markdown)");

  // Do `change`, which makes `message` taller or shorter, and keep the message in its place on the screen: the box is
  // reversed, so the browser would keep the end of the chat in place.
  const inPlace = (message, change) => {
    const top = message.getBoundingClientRect().top;
    change();
    box.scrollTop += message.getBoundingClientRect().top - top;
  };
  // Show the start of `message` when it is over the edge of the box.
  const showStart = (message) => {
    if (message.getBoundingClientRect().top < box.getBoundingClientRect().top) message.scrollIntoView();
  };

  const setFolded = (message, folded) => inPlace(message, () => {
    message.classList.toggle("folded-message", folded);
    if (!folded) return;
    // About how many lines are hidden. A table or an image counts by its height. Rounded to tens, and a few lines to
    // fives: the count tells a short rest from a long one.
    const text = textOf(message);
    const lines = (text.scrollHeight - text.clientHeight) / parseFloat(getComputedStyle(text).lineHeight);
    const step = lines < 10 ? 5 : 10;
    message.querySelector(".unfold span").textContent = `~${Math.round(lines / step) * step} lines`;
  });

  // The message the address of the page ends with.
  const linked = () => document.getElementById(location.hash.slice(1))?.closest(".message");

  // Fold what stands before the last two answers and the message over them. An answer that is still written is drawn anew
  // every second, so it is left alone.
  const foldOld = () => {
    const messages = [...box.querySelectorAll(".message")];
    const answer = messages.filter((message) => !message.matches(".mine")).at(-2);
    for (const message of messages.slice(0, Math.max(0, messages.indexOf(answer) - 1))) {
      const text = textOf(message);
      // In pixels, twice what a folded message shows: a fold that hides a line or two is not worth a click.
      if (message.matches("[hx-get]") || !text || text.offsetHeight < 240) continue;
      text.insertAdjacentHTML("afterend", '<button type="button" class="unfold">Show all <span class="muted"></span></button>');
      message.querySelector(".facts").insertAdjacentHTML("beforeend", '<button type="button" class="fold">Fold</button>');
      setFolded(message, message !== linked());
    }
  };
  foldOld();
  // The list comes anew with every message the user sends. Its box stays.
  new MutationObserver(foldOld).observe(box, { childList: true });

  box.addEventListener("click", (event) => {
    const message = event.target.closest(".message");
    const opener = event.target.closest("[aria-controls]");
    if (opener) {
      const opened = document.getElementById(opener.getAttribute("aria-controls"));
      inPlace(message, () => { opened.hidden = !opened.hidden; });
      opener.ariaExpanded = String(!opened.hidden);
      showStart(message);
    } else if (event.target.closest(".unfold")) {
      setFolded(message, false);
    } else if (event.target.closest(".fold")) {
      setFolded(message, true);
      showStart(message);
    } else if (message?.matches(".folded-message") && textOf(message).contains(event.target)) {
      // A click on a link or a player does its own work, and the end of a selection is no click.
      if (!event.target.closest("a, button, audio") && getSelection().isCollapsed) setFolded(message, false);
    }
  });

  // The search of the browser, and the Tab key, scroll the hidden part of a message to what they found there.
  box.addEventListener("scroll", ({ target }) => {
    const message = target.closest(".folded-message");
    if (message && target === textOf(message) && target.scrollTop) setFolded(message, false);
  }, true);

  // A link in the chat to another message of it.
  window.addEventListener("hashchange", () => {
    const message = linked();
    if (message?.matches(".folded-message")) setFolded(message, false);
  });
}
