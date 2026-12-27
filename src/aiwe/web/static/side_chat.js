// The script of the page of a side chat, for the form that writes the next message. It runs where its tag stands, after
// the form. htmx posts the form; this script sends it by the keyboard, and tells why a message was not sent.
{
  const form = document.querySelector(".compose");
  const refused = document.querySelector(".refused");

  form.text.addEventListener("keydown", (event) => {
    if ((event.metaKey || event.ctrlKey) && event.key === "Enter" && !event.repeat) form.requestSubmit();
  });

  // On its way the message takes no typing: the page that comes next would not have it.
  const lock = (on) => {
    form.text.readOnly = on;
    form.querySelector(".primary").disabled = on;
  };
  form.addEventListener("htmx:before:request", () => lock(true));
  form.addEventListener("htmx:finally:request", () => lock(false));

  const refuse = (why) => {
    refused.textContent = `Not sent: ${why}`;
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
