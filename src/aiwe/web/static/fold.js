// The script that folds the old long messages of a chat to their first lines. It runs where its tag stands, after the
// messages. The style sheet says how much of a folded message shows.
{
  const box = document.querySelector(".messages");
  const textOf = (message) => message.querySelector(":scope > :is(.text, .markdown)");

  // Fold or unfold `message`, which keeps its place on the screen: the box is reversed, so the browser would keep the end
  // of the chat in place.
  const setFolded = (message, folded) => {
    const top = message.getBoundingClientRect().top;
    message.classList.toggle("folded", folded);
    const button = message.querySelector(":scope > .unfold");
    button.textContent = folded ? "Show all " : "Fold";
    if (folded) {
      // About how many lines are hidden. A table or an image counts by its height. Rounded to tens, and a few lines to
      // fives: the count tells a short rest from a long one.
      const text = textOf(message);
      const lines = (text.scrollHeight - text.clientHeight) / parseFloat(getComputedStyle(text).lineHeight);
      const step = lines < 10 ? 5 : 10;
      const count = document.createElement("span");
      count.className = "muted";
      count.textContent = `~${Math.round(lines / step) * step} lines`;
      button.append(count);
    }
    box.scrollTop += message.getBoundingClientRect().top - top;
  };

  // The message the address of the page ends with.
  const linked = () => document.getElementById(location.hash.slice(1))?.closest(".message");

  // Fold what stands before the last two answers and the message over them. An answer that is still written is drawn anew
  // every second, so it is left alone.
  const foldOld = () => {
    const messages = [...box.querySelectorAll(".message")];
    const answer = messages.filter((message) => !message.matches(".mine")).at(-2);
    for (const message of messages.slice(0, Math.max(0, messages.indexOf(answer) - 1))) {
      if (message.matches("[hx-get]")) continue;
      message.querySelector(":scope > .changes")?.removeAttribute("open");
      const text = textOf(message);
      // In pixels, twice what a folded message shows: a fold that hides a line or two is not worth a click.
      if (!text || text.offsetHeight < 240) continue;
      const button = document.createElement("button");
      button.type = "button";
      button.className = "unfold";
      text.after(button);
      setFolded(message, message !== linked());
    }
  };
  foldOld();
  // The list comes anew with every message the user sends. Its box stays.
  new MutationObserver(foldOld).observe(box, { childList: true });

  box.addEventListener("click", (event) => {
    const message = event.target.closest(".message");
    if (event.target.closest(".unfold")) {
      const folded = !message.matches(".folded");
      setFolded(message, folded);
      // The end of a long message was on the screen: its start is what shows now.
      if (folded && message.getBoundingClientRect().top < box.getBoundingClientRect().top) message.scrollIntoView();
    } else if (message?.matches(".folded") && textOf(message).contains(event.target)) {
      // A click on a link or a player does its own work, and the end of a selection is no click.
      if (!event.target.closest("a, button, audio") && getSelection().isCollapsed) setFolded(message, false);
    }
  });

  // The search of the browser, and the Tab key, scroll the hidden part of a message to what they found there.
  box.addEventListener("scroll", ({ target }) => {
    if (target.scrollTop && target.parentElement.matches(".folded")) setFolded(target.parentElement, false);
  }, true);

  // A link in the chat to another message of it.
  window.addEventListener("hashchange", () => {
    const message = linked();
    if (message?.matches(".folded")) setFolded(message, false);
  });
}
