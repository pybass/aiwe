// The script of the page of a side chat. It runs where its tag stands, after the bar and the form that writes the next
// message, which a user who may not write here does not get. htmx posts that form and the one in the menu of the bar that
// deletes the side chat; this script sends a message by the keyboard, and tells why one of the two was refused.
{
  const compose = document.querySelector(".compose");
  const refused = document.querySelector(".refused");

  if (compose) {
    compose.text.addEventListener("keydown", (event) => {
      if ((event.metaKey || event.ctrlKey) && event.key === "Enter" && !event.repeat) compose.requestSubmit();
    });

    // On its way the message takes no typing: the page that comes next would not have it.
    const lock = (on) => {
      compose.text.readOnly = on;
      compose.querySelector(".primary").disabled = on;
    };
    compose.addEventListener("htmx:before:request", () => lock(true));
    compose.addEventListener("htmx:finally:request", () => lock(false));
  }

  for (const form of document.querySelectorAll(".compose, .chat-bar form")) {
    const refuse = (why) => {
      refused.textContent = `${form === compose ? "Not sent" : "Not deleted"}: ${why}`;
      refused.hidden = false;
    };
    form.addEventListener("htmx:response:error", (event) => {
      const { response, text } = event.detail.ctx;
      refuse(response.status === 401 ? "you are signed out" : text);
    });
    form.addEventListener("htmx:error", (event) => {
      if (!event.detail.ctx?.response) refuse("no connection to the server");
    });
  }
}
