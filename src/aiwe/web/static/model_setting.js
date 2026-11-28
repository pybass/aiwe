// The script of the lists of `model_setting.html`: the effort list follows the model list of the same setting.
// On the capture phase, so the effort is already the new one when a script of the page reads the two lists on the
// same change.
document.addEventListener("change", ({ target }) => {
  if (!target.matches("select.model")) return;
  const picked = target.selectedOptions[0];
  const efforts = picked.dataset.efforts ? picked.dataset.efforts.split(" ") : [];
  const list = target.closest(".model-setting").querySelector(".effort");
  list.replaceChildren(...(efforts.length ? efforts : ["none"]).map((effort) => new Option(effort, effort, false, effort === picked.dataset.effort)));
  // Disabled: a plain form must not post an effort for the default, or for a model that has none.
  list.disabled = !target.value || !efforts.length;
}, true);
