// The script of the two panes of a project page, the files and the chats. A drag on the handle beside a pane sets its
// width, and a double click on the handle gives the default width back. The browser keeps the width, one for every
// project; the style sheet holds its limits. The button in the header hides both panes and brings them back, and the
// browser keeps that too. The tag stands before the shell: set after the shell is drawn, what is kept would make every
// page open with the default panes and jump. It stands after the header, so the button is there.
{
  const root = document.documentElement;
  for (const name of ["files", "chats"]) {
    const width = Number(localStorage.getItem(`${name}-width`));
    if (width > 0) root.style.setProperty(`--${name}-width`, `${width}px`);
  }

  const button = document.querySelector(".expand");
  const expand = (on) => {
    root.classList.toggle("expanded", on);
    button.ariaPressed = on;
    button.title = button.ariaLabel = on ? "Show the files and the chats" : "Hide the files and the chats";
  };
  expand(localStorage.getItem("expanded") === "1");
  button.addEventListener("click", () => {
    const on = !root.classList.contains("expanded");
    localStorage.setItem("expanded", on ? "1" : "0");
    expand(on);
  });

  // The drag that goes on: the name of its pane, the pane, the x of the pointer and the width of the pane at the
  // start, and 1 or -1 for a pane that grows as the pointer goes right or left. Undefined between drags.
  let drag;

  // The handles come after this script, so the events are caught on the document.
  document.addEventListener("pointerdown", (event) => {
    const handle = event.target.closest(".handle");
    if (!handle || event.button !== 0) return;
    const name = handle.dataset.pane;
    const pane = name === "files" ? handle.previousElementSibling : handle.nextElementSibling;
    drag = { name, pane, x: event.clientX, width: pane.getBoundingClientRect().width, sign: name === "files" ? 1 : -1 };
    // The moves keep coming while the pointer is over a PDF or outside the window.
    handle.setPointerCapture(event.pointerId);
  });

  document.addEventListener("pointermove", (event) => {
    if (drag) root.style.setProperty(`--${drag.name}-width`, `${drag.width + drag.sign * (event.clientX - drag.x)}px`);
  });

  const end = (event) => {
    if (!drag) return;
    // A click that moved nothing keeps nothing. The width the pane has is kept, not the one the pointer asked for:
    // the style sheet may have cut it.
    if (event.clientX !== drag.x) {
      const width = Math.round(drag.pane.getBoundingClientRect().width);
      root.style.setProperty(`--${drag.name}-width`, `${width}px`);
      localStorage.setItem(`${drag.name}-width`, width);
    }
    drag = undefined;
  };
  document.addEventListener("pointerup", end);
  document.addEventListener("pointercancel", end);

  document.addEventListener("dblclick", (event) => {
    const name = event.target.closest(".handle")?.dataset.pane;
    if (!name) return;
    root.style.removeProperty(`--${name}-width`);
    localStorage.removeItem(`${name}-width`);
  });
}
