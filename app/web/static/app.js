// Small helpers for the session pages. Everything except adding and removing cards, a preview of
// the photos and the live progress also works without this file.
"use strict";

// Dates come in UTC.
for (const time of document.querySelectorAll("time[datetime]")) {
  time.textContent = new Date(time.dateTime).toLocaleString("ru", {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

// --- Progress: ask the same page again and take its list of steps.

const progress = document.getElementById("progress");
if (progress) setTimeout(updateProgress, 1500);

async function updateProgress() {
  try {
    const response = await fetch(location.href);
    const page = parse(await response.text());
    const fresh = page.getElementById("progress");
    if (!fresh || page.title !== document.title || headline(page) !== headline(document)) {
      // Whoever listens to the old recording is not cut off.
      if (!isListening()) {
        location.reload();
        return;
      }
    } else if (fresh.innerHTML !== progress.innerHTML) {
      progress.innerHTML = fresh.innerHTML;
    }
  } catch {
    // The phone lost the network; the next try may work.
  }
  setTimeout(updateProgress, 1500);
}

function isListening() {
  return [...document.querySelectorAll("audio")].some((audio) => !audio.paused && !audio.error);
}

function headline(page) {
  return page.querySelector("h1")?.textContent;
}

function parse(html) {
  return new DOMParser().parseFromString(html, "text/html");
}

// --- Photos: a phone camera returns one photo at a time, so every choice adds to the earlier ones.

for (const box of document.querySelectorAll("[data-photos]")) {
  const input = box.querySelector("input");
  const list = box.querySelector(".thumbs");
  let files = [];
  box.classList.add("enhanced");

  input.addEventListener("change", () => {
    const known = new Set(files.map(fileKey));
    files = [...files, ...[...input.files].filter((file) => !known.has(fileKey(file)))];
    show();
  });

  function show() {
    const chosen = new DataTransfer();
    for (const file of files) chosen.items.add(file);
    input.files = chosen.files;
    for (const image of list.querySelectorAll("img")) URL.revokeObjectURL(image.src);
    list.replaceChildren(...files.map(thumb));
    list.hidden = files.length === 0;
  }

  function thumb(file) {
    const item = document.createElement("li");
    const image = document.createElement("img");
    image.src = URL.createObjectURL(file);
    image.alt = file.name; // shown when the browser cannot display HEIC
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "remove";
    remove.textContent = "×";
    remove.setAttribute("aria-label", "Убрать фото");
    remove.addEventListener("click", () => {
      files = files.filter((other) => other !== file);
      show();
    });
    item.append(image, remove);
    return item;
  }
}

function fileKey(file) {
  return [file.name, file.size, file.lastModified].join("/");
}

// --- People and cards on the review page

let added = 0;

document.addEventListener("click", (event) => {
  const button = event.target.closest("button");
  if (!button) return;
  if ("remove" in button.dataset) {
    const box = button.closest("[data-removable]");
    const texts = [...box.querySelectorAll("input:not([type=checkbox]), textarea")];
    const isFilledPerson = box.matches(".person") && texts.some((field) => field.value.trim());
    if (!isFilledPerson || confirm("Убрать человека вместе со всеми картами?")) box.remove();
  } else if (button.dataset.add === "person") {
    addFrom("new-person", button.previousElementSibling, {
      __zone__: button.dataset.zone,
      __person__: `new${++added}`,
    });
  } else if (button.dataset.add === "card") {
    addFrom("new-card", button.previousElementSibling, {
      __prefix__: button.dataset.prefix,
      __card__: `new${++added}`,
    });
  }
});

function addFrom(template, list, names) {
  let html = document.getElementById(template).innerHTML;
  for (const [mark, name] of Object.entries(names)) html = html.replaceAll(mark, name);
  list.insertAdjacentHTML("beforeend", html);
  list.lastElementChild.querySelector("input, textarea").focus();
}

// Older phones do not know field-sizing, and a long card would not be readable.
if (!CSS.supports("field-sizing", "content")) {
  const fit = (area) => {
    area.style.height = "auto";
    area.style.height = `${area.scrollHeight + 2}px`; // with the borders
  };
  document.querySelectorAll("textarea").forEach(fit);
  document.addEventListener("input", (event) => event.target.matches("textarea") && fit(event.target));
}

// --- Forms with photos: sent in the background, so that an error does not lose the chosen photos.

for (const form of document.querySelectorAll("form[data-upload]")) {
  const message = form.querySelector(".form-message");
  let busy = false;
  let sent = false;

  // The browser may bring the page back from memory after it was sent.
  addEventListener("pageshow", (event) => {
    if (event.persisted && sent) location.reload();
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (busy) return;
    const problem = findProblem(form);
    if (problem) {
      say(problem, true);
      return;
    }
    const data = new FormData(form);
    if (event.submitter?.name) data.append(event.submitter.name, event.submitter.value);
    setBusy(true);
    say(hasPhotos(form) ? "Загружаю фото…" : "Сохраняю…", false);
    try {
      // Not form.action: that finds the buttons with this name.
      const url = form.getAttribute("action");
      const response = await fetch(url, { method: "POST", body: data });
      if (response.redirected && new URL(response.url).pathname === "/login") {
        say("Вход устарел. Войдите в другой вкладке и отправьте форму ещё раз.", true);
      } else if (response.redirected) {
        sent = true;
        location.assign(response.url);
        return;
      } else {
        showErrors(await response.text(), response.status);
      }
    } catch {
      say("Нет связи с сервером. Всё осталось на странице, попробуйте ещё раз.", true);
    }
    setBusy(false);
  });

  function showErrors(html, status) {
    const page = parse(html);
    const errors = [...page.querySelectorAll("[role=alert]:not([hidden]) p, p[role=alert]:not([hidden])")];
    const fallback = status === 413 ? "Слишком много данных за один раз." : "Сервер не ответил.";
    say(errors.map((error) => error.textContent).join("\n") || fallback, true);
    // The edits may be saved already, so the next attempt must know the new revision.
    for (const fresh of page.querySelectorAll("form[data-upload] input[type=hidden]")) {
      form.elements[fresh.name].value = fresh.value;
    }
  }

  function setBusy(value) {
    busy = value;
    for (const button of form.querySelectorAll("button")) button.disabled = value;
  }

  function say(text, isError) {
    message.textContent = text;
    message.classList.toggle("error", isError);
    message.hidden = false;
  }
}

function hasPhotos(form) {
  return [...form.querySelectorAll("input[type=file]")].some((input) => input.files.length);
}

function findProblem(form) {
  let bytes = 0;
  for (const box of form.querySelectorAll("[data-photos]")) {
    const files = box.querySelector("input").files;
    if (files.length > Number(box.dataset.max)) {
      return `Не больше ${box.dataset.max} фото в одной части.`;
    }
    for (const file of files) bytes += file.size;
  }
  if (bytes > Number(form.dataset.maxBytes)) {
    return "Фото вместе слишком большие. Уберите часть из них.";
  }
  return "";
}
