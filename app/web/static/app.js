// Small helpers for the session pages. Everything except adding and removing cards, a preview of
// the photos and the live progress also works without this file.
"use strict";

// Dates come in UTC.
function localizeDates(root) {
  for (const time of root.querySelectorAll("time[datetime]")) {
    time.textContent = new Date(time.dateTime).toLocaleString("ru", {
      dateStyle: "medium",
      timeStyle: "short",
    });
  }
}

localizeDates(document);

// Narrow screens show the tabs in one row that can be moved.
document.querySelector(".tabs [aria-current]")?.scrollIntoView({ block: "nearest", inline: "center" });

// A field that the browser complains about may be in a closed part.
document.addEventListener("invalid", (event) => {
  for (let part = event.target.closest("details"); part; part = part.parentElement.closest("details")) {
    part.open = true;
  }
}, true);

// A plain form whose answer takes long says that it is on its way.
document.addEventListener("submit", ({ submitter }) => {
  if (!submitter?.dataset.wait) return;
  submitter.textContent = submitter.dataset.wait;
  // Later, because the browser leaves out disabled buttons.
  setTimeout(() => submitter.form.querySelectorAll("button").forEach((button) => (button.disabled = true)));
  addEventListener("pageshow", (event) => event.persisted && location.reload());
});

// --- Progress: ask the same page again and take its steps, or its list of games.

const progress = document.getElementById("progress");
const PAUSE = progress?.matches(".sessions") ? 5000 : 1500;
if (progress) setTimeout(updateProgress, PAUSE);

async function updateProgress() {
  try {
    const response = await fetch(location.href);
    const page = parse(await response.text());
    const fresh = page.getElementById("progress");
    if (!fresh && page.querySelector("audio") && document.querySelector("audio")) {
      announceRecording(page);
      return;
    }
    if (!fresh || page.title !== document.title || headline(page) !== headline(document)) {
      location.reload();
      return;
    }
    localizeDates(fresh);
    if (fresh.innerHTML !== progress.innerHTML) progress.innerHTML = fresh.innerHTML;
  } catch {
    // The phone lost the network; the next try may work.
  }
  setTimeout(updateProgress, PAUSE);
}

// No reload: it would cut off whoever listens to the old recording.
function announceRecording(page) {
  const failure = page.querySelector("[role=alert]");
  const link = document.createElement("a");
  link.href = location.pathname;
  link.textContent = failure ? "Обновить страницу" : "Открыть новую запись";
  progress.replaceChildren(failure ? failure.textContent.trim() : "Новая запись готова.", " ", link);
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
    remove.setAttribute("aria-label", `Убрать фото ${file.name}`);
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
    const isFilled = texts.some((field) => field.value.trim());
    if (isFilled && box.matches(".card-row")) hideCard(box);
    else if (!isFilled || confirm("Убрать человека вместе со всеми картами?")) box.remove();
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

// A tap beside the checkbox must not cost a card. Outside the page its fields are not sent.
function hideCard(row) {
  const note = document.createElement("li");
  note.className = "undo";
  const back = document.createElement("button");
  back.type = "button";
  back.className = "secondary";
  back.textContent = "Вернуть";
  back.addEventListener("click", () => note.replaceWith(row));
  note.append("Карта убрана.", back);
  row.replaceWith(note);
  back.focus();
}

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
  let dirty = false;
  let hiding = 0;

  for (const kind of ["input", "change", "click"]) {
    form.addEventListener(kind, (event) => {
      if (kind === "click" && !event.target.closest(".remove, .undo, [data-add]")) return;
      dirty = true;
      event.target.removeAttribute("aria-invalid");
      if (!busy) message.hidden = true; // it may be about what was just corrected
    });
  }

  addEventListener("beforeunload", (event) => {
    if ((dirty || busy) && !sent) event.preventDefault();
  });
  // Whoever deletes the game does not need its edits.
  document.addEventListener("submit", (event) => {
    if (event.target.closest(".danger")) dirty = false;
  });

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
    const button = event.submitter;
    if (button && "again" in button.dataset && !mayReplaceCards(form, button)) return;
    const data = new FormData(form);
    if (button?.name) data.append(button.name, button.value);
    let saved = false;
    dirty = false; // what is typed from now on is not in this request
    setBusy(true);
    // After any other button the page is left, and what is typed meanwhile would be lost.
    if (button?.value !== "save") setLocked(true);
    say(hasPhotos(form) ? "Загружаю фото…" : "Сохраняю…", false);
    try {
      // Not form.action: that finds the buttons with this name.
      const url = form.getAttribute("action");
      const response = await fetch(url, { method: "POST", body: data });
      if (response.redirected && new URL(response.url).pathname === "/login") {
        say("Вход устарел. Войдите в другой вкладке и отправьте форму ещё раз.", true);
      } else if (response.redirected && new URL(response.url).searchParams.has("saved")) {
        // Without a reload, which would lead back to the top of a long page.
        takeFresh(await response.text(), "[data-fresh]");
        saved = true;
        const warning = document.getElementById("repeated-names")?.textContent;
        const result = dirty ? "Сохранено, но последние правки ещё нет." : "Сохранено.";
        say([result, warning].filter(Boolean).join("\n"), false);
        if (!dirty && !warning) hiding = setTimeout(() => (message.hidden = true), 4000);
      } else if (response.redirected) {
        sent = true;
        location.assign(response.url);
        return;
      } else {
        const html = await response.text();
        showErrors(html, response.status);
        // The edits may be saved already, so the next attempt must know the new revision.
        takeFresh(html, "input[data-fresh]");
        if (!button?.name || button.value === "confirm") showGaps(form);
      }
    } catch {
      say("Нет связи с сервером. Всё осталось на странице, попробуйте ещё раз.", true);
    }
    dirty ||= !saved;
    setBusy(false);
    setLocked(false);
  });

  function showErrors(html, status) {
    const page = parse(html);
    const errors = [...page.querySelectorAll("[role=alert]:not([hidden]) p, p[role=alert]:not([hidden])")];
    const fallback = status === 413 ? "Слишком много данных за один раз." : "Сервер не ответил.";
    say(errors.map((error) => error.textContent).join("\n") || fallback, true);
  }

  function setBusy(value) {
    busy = value;
    for (const field of form.elements) if (field.matches("button")) field.disabled = value;
  }

  // Not the whole form: an inert message would not be read out.
  function setLocked(value) {
    for (const part of form.children) part.inert = value && part !== message;
  }

  function say(text, isError) {
    clearTimeout(hiding);
    message.textContent = text;
    message.classList.toggle("error", isError);
    message.hidden = false;
  }
}

function takeFresh(html, selector) {
  for (const fresh of parse(html).querySelectorAll(selector)) {
    document.querySelector(`[data-fresh="${fresh.dataset.fresh}"]`)?.replaceWith(fresh);
  }
}

function showGaps(form) {
  const gaps = [...form.querySelectorAll("[data-needed]")].filter((field) => !field.value.trim());
  for (const field of gaps) field.setAttribute("aria-invalid", "true");
  gaps[0]?.scrollIntoView({ block: "center" });
}

// Recognising replaces the cards of a zone together with the edits.
function mayReplaceCards(form, button) {
  const zones = button.value === "refresh.all"
    ? [...form.querySelectorAll("[data-failed]")].map((mark) => mark.closest("section"))
    : [button.closest("section")];
  const fields = zones.flatMap((zone) => [...zone.querySelectorAll("textarea, .person input[name$=name]")]);
  return !fields.some((field) => field.value.trim())
    || confirm("Новое распознавание заменит то, что уже есть в этой части, вместе с вашими правками. Продолжить?");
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
