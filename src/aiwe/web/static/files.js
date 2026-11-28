// The script of the files pane on a project page. It runs where its tag stands, after the tree. The tree holds the
// entries of the open folders alone, so this script tells the server which folders are open, and fetches the tree
// again when the user opens one that came without its entries.
{
  const tree = document.getElementById("files");

  // Every fetch of the tree names the open folders.
  tree.addEventListener("htmx:config:request", (event) => {
    for (const folder of tree.querySelectorAll("details[open]")) event.detail.ctx.request.body.append("open", folder.dataset.path);
  });

  // `toggle` does not bubble, so it is caught on its way down. It also fires for a folder that is open when the page
  // loads: that one has its list.
  tree.addEventListener("toggle", (event) => {
    if (event.target.open && !event.target.querySelector(":scope > ul")) tree.dispatchEvent(new Event("files"));
  }, true);
}
