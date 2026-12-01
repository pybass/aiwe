// The script of the files pane on a project page. It runs where its tag stands, after the tree. The tree holds the
// entries of the open folders alone, so this script tells the server which folders are open, and fetches the tree
// again when the user opens one that came without its entries. It also turns the tree of all files on and off, and
// serves the menu of a file: it copies the path, and asks before a file is deleted.
{
  const tree = document.getElementById("files");

  // The button of the heading gives the tree of all files, or the main view again. A cookie keeps the choice, one for
  // every project: the server reads it with each page and each fetch of the tree.
  const button = document.querySelector(".all-files");
  button.addEventListener("click", () => {
    const all = !document.cookie.includes("all_files=1");
    document.cookie = `all_files=1; path=/; samesite=lax; max-age=${all ? 31536000 : 0}`;
    button.firstElementChild.hidden = all;
    button.lastElementChild.hidden = !all;
    tree.dispatchEvent(new Event("files"));
  });

  // Every fetch of the tree names the open folders. A request of a menu inside the tree passes here too, and names none.
  tree.addEventListener("htmx:config:request", (event) => {
    if (event.target !== tree) return;
    for (const folder of tree.querySelectorAll("details[open]")) event.detail.ctx.request.body.append("open", folder.dataset.path);
  });

  // `toggle` does not bubble, so it is caught on its way down. It also fires for a folder that is open when the page
  // loads: that one has its list.
  tree.addEventListener("toggle", (event) => {
    if (event.target.open && !event.target.querySelector(":scope > ul")) tree.dispatchEvent(new Event("files"));
  }, true);

  // `Copy path` in the menu of a file: the path as an agent takes it in a message. The button says so until the menu
  // is fetched again.
  tree.addEventListener("click", (event) => {
    const button = event.target.closest("[data-copy]");
    if (!button) return;
    navigator.clipboard.writeText(button.dataset.copy);
    button.textContent = "Copied";
  });

  // A form of a menu that deletes asks first. Caught on its way down, so htmx never posts a form the user took back.
  tree.addEventListener("submit", (event) => {
    const question = event.target.dataset.confirm;
    if (question && !confirm(question)) {
      event.preventDefault();
      event.stopPropagation();
    }
  }, true);
}
