// Handles the search form and renders matching chunks as cards.
import { search, populateDepartmentSelect } from "./common.js";

let form;
let textInput;
let limitInput;
let counter;
let submitButton;
let resultsArea;
let departmentSelect;

// Creates a DOM element with an optional class name and text content.
function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

// Keeps the visible character count in sync with the textarea.
function updateCounter() {
  counter.textContent = `${textInput.value.length} / 1024`;
}

// Replaces the results area with a spinner.
function showLoading() {
  const wrapper = el("div", "alert alert-info");
  wrapper.append(el("span", "spinner"), el("span", "", " جار البحث..."));
  resultsArea.replaceChildren(wrapper);
}

// Replaces the results area with a single alert.
function showAlert(kind, message) {
  resultsArea.replaceChildren(el("div", `alert alert-${kind}`, message));
}

// Shows an unexpected response signal without guessing what it means.
function showUnknownSignal(signal) {
  const alert = el("div", "alert alert-error");
  alert.append(
    el("span", "", "إشارة غير متوقعة من الخادم:"),
    el("code", "code-block", String(signal ?? ""))
  );
  resultsArea.replaceChildren(alert);
}

// Adds a metadata row only when the server sent a usable value.
function addMetaRow(list, label, value, className) {
  if (value === null || value === undefined || value === "") return;
  const text = String(value);
  const cell = el("dd", className, text);
  if (className === "code-block" || label === "الصفحة") cell.dir = "ltr";
  else cell.dir = "auto";
  list.append(el("dt", "", label), cell);
}

// Builds one result card from a search hit.
function createResultCard(item, index) {
  const card = el("li", "result-card");
  const head = el("div", "result-card__head");

  const scoreValue = Number(item.score);
  const hasScore = Number.isFinite(scoreValue);
  const scoreText = hasScore ? scoreValue.toFixed(2) : String(item.score ?? "—");

  const scoreBox = el("div", "result-card__score");
  scoreBox.append(el("span", "", "الدرجة"), el("code", "code-block", scoreText));

  const bar = el("div", "score-bar");
  bar.setAttribute("aria-hidden", "true");
  const fill = el("div", "score-bar__fill");
  const percent = hasScore ? Math.max(0, Math.min(100, scoreValue * 100)) : 0;
  fill.style.inlineSize = `${percent}%`;
  bar.append(fill);
  scoreBox.append(bar);

  head.append(el("h2", "result-card__title", `نتيجة ${index}`), scoreBox);

  const meta = el("dl", "kv result-card__meta");
  const metadata = item.metadata ?? {};
  addMetaRow(meta, "معرّف المقطع", item.chunk_id, "code-block");
  addMetaRow(meta, "المصدر", metadata.source);
  addMetaRow(meta, "نوع المستند", metadata.doc_type);
  addMetaRow(meta, "الصفحة", metadata.page);
  addMetaRow(meta, "القسم", metadata.section);
  addMetaRow(meta, "تاريخ السريان", metadata.effective_date);
  addMetaRow(meta, "اللغة", metadata.language);

  const text = el("p", "result-card__text", String(item.text ?? ""));
  text.dir = "auto";

  card.append(head, meta, text);
  return card;
}

// Renders all hits as a list of cards.
function renderResults(items) {
  const list = el("ul", "result-list");
  items.forEach((item, index) => list.append(createResultCard(item, index + 1)));
  resultsArea.replaceChildren(list);
}

// Runs one search request and renders its outcome.
async function runSearch() {
  const text = textInput.value.trim();
  if (!text) {
    showAlert("info", "اكتب نصًا للبحث أولًا.");
    return;
  }

  const departmentId = departmentSelect?.value || "";
  if (!departmentId) {
    showAlert("info", "اختر القسم أولًا.");
    return;
  }

  const parsedLimit = Number.parseInt(limitInput.value, 10);
  const limit = Number.isInteger(parsedLimit) && parsedLimit >= 1 ? parsedLimit : 5;

  submitButton.disabled = true;
  showLoading();

  const result = await search(text, limit, departmentId);

  if (result.error) {
    showAlert("error", result.error);
  } else if (result.status === 200 && result.data?.signal === "vectordb_search_success") {
    const items = Array.isArray(result.data.results) ? result.data.results : [];
    if (items.length === 0) showAlert("info", "لم يتم العثور على نتائج مطابقة.");
    else renderResults(items);
  } else if (result.status === 400 && result.data?.signal === "vectordb_search_error") {
    showAlert("info", "لم يتم العثور على نتائج أو كان التضمين فارغًا. جرّب نصًا مختلفًا.");
  } else {
    showUnknownSignal(result.data?.signal);
  }

  submitButton.disabled = false;
}

// Wires up the form and its keyboard shortcut.
export async function initSearch() {
  form = document.getElementById("search-form");
  textInput = document.getElementById("search-text");
  limitInput = document.getElementById("search-limit");
  counter = document.getElementById("text-counter");
  submitButton = document.getElementById("search-button");
  resultsArea = document.getElementById("search-results");
  departmentSelect = document.getElementById("search-department");

  submitButton.disabled = true;
  const departmentsLoaded = departmentSelect
    ? await populateDepartmentSelect(departmentSelect)
    : true;
  if (departmentSelect && !departmentsLoaded) {
    showAlert("error", "تعذر تحميل الأقسام. البحث معطل حتى تختار قسمًا صالحًا.");
  }
  submitButton.disabled = Boolean(departmentSelect) && !departmentsLoaded;

  updateCounter();
  textInput.addEventListener("input", updateCounter);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    runSearch();
  });
  textInput.addEventListener("keydown", (event) => {
    if (event.ctrlKey && event.key === "Enter") form.requestSubmit();
  });
}
