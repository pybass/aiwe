// The script of the sound players, on a page inside a project: in a Markdown file, in an answer, and on the page of a
// sound. All of it listens on the document: an answer that comes later brings its players with it. The events of a player
// do not bubble, so they are caught on their way down.
{
  // The seconds that *hash*, the end of an address, names as `#t=4.1`; undefined when it names no moment.
  const moment = (hash) => /^#t=(\d+(?:\.\d+)?)$/.exec(hash)?.[1];

  // A sound that starts pauses the one that plays.
  document.addEventListener("play", (event) => {
    for (const audio of document.querySelectorAll("audio")) if (audio !== event.target) audio.pause();
  }, true);

  // A link to a moment plays the player under it, or the first one of that sound in the same text. With none, or when the
  // sound did not load, it opens the page of the sound, as any link does.
  document.addEventListener("click", (event) => {
    const link = event.target.closest("a[data-sound]");
    if (!link || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const audio = link.closest(".sound")?.querySelector("audio")
      ?? [...link.closest(".markdown").querySelectorAll("audio")].find((audio) => audio.dataset.path === link.dataset.sound);
    if (!audio || audio.error) return;
    event.preventDefault();
    audio.currentTime = moment(link.hash);
    audio.play();
  });

  // The button beside a player names the moment, and copies the one of the click: `copy.js` takes the text after this.
  document.addEventListener("timeupdate", ({target: audio}) => {
    const seconds = Math.floor(audio.currentTime);
    audio.nextElementSibling.title = `Copy link at ${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
  }, true);
  document.addEventListener("click", (event) => {
    const button = event.target.closest(".player [data-copy]");
    if (!button) return;
    const audio = button.previousElementSibling;
    // Tenths, rounded down, so that the start of a note is not cut. Chrome gives 4.1 as 4.099999: milliseconds come first.
    const tenths = Math.floor(Math.round(audio.currentTime * 1000) / 100);
    // A space would end the link in a message. `%` is encoded too: the app decodes the path.
    const path = audio.dataset.path.replace(/[%\s]/g, encodeURIComponent);
    button.dataset.copy = `${path}#t=${tenths / 10}`;
  }, true);

  // The page of a sound starts at the moment its address names. The server never sees that part of the address.
  const startAtAddress = () => {
    const audio = document.querySelector(".page > .player audio");
    const seconds = moment(location.hash);
    if (audio && seconds) audio.currentTime = seconds;
  };
  document.addEventListener("DOMContentLoaded", startAtAddress);
  window.addEventListener("hashchange", startAtAddress);
}
