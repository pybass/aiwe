// The script of the buttons that copy, on a page inside a project: the path of a file, the link to a chat or to a
// message. `data-copy` on a button holds the text, as an agent takes it in a message. The button holds two children:
// what it shows, and what it shows once it has copied. It goes back by itself: the menu of a chat is not fetched
// again, and would say so for good.
document.addEventListener("click", (event) => {
  const button = event.target.closest("[data-copy]");
  if (!button) return;
  navigator.clipboard.writeText(button.dataset.copy);
  button.classList.add("copied");
  setTimeout(() => button.classList.remove("copied"), 2000);
});
