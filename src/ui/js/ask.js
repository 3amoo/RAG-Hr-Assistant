// Handles the question form and renders grounded answers with citations.
import { answer, getSettings, populateDepartmentSelect } from "./common.js";

let form;
let textInput;
let limitInput;
let counter;
let submitButton;
let resultArea;
let departmentSelect;
let newConversationButton;

// Creates a DOM element with an optional class name and text content.
function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function getConversationStorageKey(departmentId) {
  const { projectId } = getSettings();
  return `ragConversation:${projectId}:${departmentId}`;
}

function getCurrentConversationId(departmentId) {
  return localStorage.getItem(getConversationStorageKey(departmentId));
}

function saveCurrentConversationId(departmentId, conversationId) {
  localStorage.setItem(
    getConversationStorageKey(departmentId),
    String(conversationId)
  );
}

// Keeps the visible character count in sync with the textarea.
function updateCounter() {
  counter.textContent = `${textInput.value.length} / 1024`;
}

// Replaces the result area with a spinner.
function showLoading() {
  const wrapper = el("div", "alert alert-info");
  wrapper.append(el("span", "spinner"), el("span", "", " جار الإجابة..."));
  resultArea.replaceChildren(wrapper);
}

// Replaces the result area with a single alert.
function showAlert(kind, message) {
  resultArea.replaceChildren(el("div", `alert alert-${kind}`, message));
}

// Shows an unexpected response signal without guessing what it means.
function showUnknownSignal(signal) {
  const alert = el("div", "alert alert-error");
  alert.append(
    el("span", "", "إشارة غير متوقعة من الخادم:"),
    el("code", "code-block", String(signal ?? ""))
  );
  resultArea.replaceChildren(alert);
}

// Formats a score to two decimals, falling back to the raw value.
function formatScore(value) {
  const numeric = Number(value);
  return Number.isFinite(numeric) ? numeric.toFixed(2) : String(value ?? "—");
}

// Adds a citation metadata row only when the server sent a usable value.
function addMetaRow(list, label, value, isNumber) {
  if (value === null || value === undefined || value === "") return;
  const cell = el("dd", "", String(value));
  cell.dir = isNumber ? "ltr" : "auto";
  list.append(el("dt", "", label), cell);
}

// Builds one citation item from the answer response.
function createCitation(item, index) {
  const card = el("li", "citation-card");

  const head = el("div", "citation-card__head");
  head.append(
    el("span", "badge badge-info", `اقتباس ${index}`),
    el("code", "code-block", formatScore(item.score))
  );

  const meta = el("dl", "kv");
  addMetaRow(meta, "اسم الملف", item.asset_name, false);
  addMetaRow(meta, "نوع المستند", item.doc_type, false);
  addMetaRow(meta, "الصفحة", item.page, true);
  addMetaRow(meta, "القسم", item.section, false);
  addMetaRow(meta, "تاريخ السريان", item.effective_date, false);
  addMetaRow(meta, "اللغة", item.language, false);

  const quote = el("blockquote", "citation-card__quote", String(item.quote ?? ""));
  quote.dir = "auto";

  card.append(head, meta, quote);
  return card;
}

// Shows the answer, its confidence badge, and any cited sources.
function showSuccess(data) {
  const card = el("div", "answer-card");
  const head = el("div", "answer-card__head");
  head.append(el("h2", "", "الإجابة"));

  const lowConfidence = Boolean(data.low_confidence);
  head.append(
    el("span", `badge ${lowConfidence ? "badge-warning" : "badge-success"}`,
      lowConfidence ? "ثقة منخفضة" : "مدعومة بالنصوص")
  );

  const text = el("p", "answer-card__text", String(data.answer ?? ""));
  text.dir = "auto";
  card.append(head, text);

  const citations = Array.isArray(data.citations) ? data.citations : [];
  if (citations.length > 0) {
    card.append(el("h3", "", "الاقتباسات"));
    const list = el("ol", "result-list");
    citations.forEach((item, index) => list.append(createCitation(item, index + 1)));
    card.append(list);
  }

  resultArea.replaceChildren(card);
}

// Shows a distinct refusal state without exposing scoring internals.
function showRefused() {
  const box = el("div", "alert alert-warning");
  box.append(
    el("h2", "", "لم أتمكن من الإجابة"),
    el("p", "", "لم أجد ما يكفي من معلومات ذات صلة في المستندات. جرّب إعادة صياغة السؤال أو رفع مستند ذي صلة.")
  );
  resultArea.replaceChildren(box);
}

// Runs one question and renders its outcome.
async function runAsk() {
  const text = textInput.value.trim();
  if (!text) {
    showAlert("info", "اكتب سؤالك أولًا.");
    return;
  }

  const departmentId = Number(departmentSelect.value);
  if (!Number.isInteger(departmentId) || departmentId < 1) {
    showAlert("info", "اختر القسم أولًا.");
    return;
  }

  const parsedLimit = Number.parseInt(limitInput.value, 10);
  const limit = Number.isInteger(parsedLimit) && parsedLimit >= 1 ? parsedLimit : 5;
  const conversationId = getCurrentConversationId(departmentId);

  submitButton.disabled = true;
  newConversationButton.disabled = true;
  showLoading();

  try {
    const result = await answer(text, limit, departmentId, conversationId);

    const returnedConversationId = result.data?.conversation_id;
    if (returnedConversationId) {
      saveCurrentConversationId(departmentId, returnedConversationId);
    }

    if (result.error) {
      showAlert("error", result.error);
    } else if (result.data?.signal === "rag_answer_success") {
      showSuccess(result.data);
    } else if (result.data?.signal === "rag_answer_refused") {
      showRefused();
    } else {
      showUnknownSignal(result.data?.signal);
    }
  } finally {
    submitButton.disabled = false;
    newConversationButton.disabled = false;
  }
}

// Wires up the form and its keyboard shortcut.
export async function initAsk() {
  form = document.getElementById("ask-form");
  textInput = document.getElementById("ask-text");
  limitInput = document.getElementById("ask-limit");
  counter = document.getElementById("text-counter");
  submitButton = document.getElementById("ask-button");
  resultArea = document.getElementById("ask-result");
  departmentSelect = document.getElementById("ask-department");
  newConversationButton = document.getElementById("new-conversation-button");

  submitButton.disabled = true;
  newConversationButton.disabled = true;
  const loaded = await populateDepartmentSelect(departmentSelect);
  if (!loaded) {
    showAlert("error", "تعذر تحميل الأقسام. الإرسال معطل حتى تختار قسمًا صالحًا.");
    return;
  }

  submitButton.disabled = false;
  newConversationButton.disabled = false;

  updateCounter();
  textInput.addEventListener("input", updateCounter);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    runAsk();
  });
  textInput.addEventListener("keydown", (event) => {
    if (event.ctrlKey && event.key === "Enter") form.requestSubmit();
  });

  newConversationButton.addEventListener("click", () => {
    const departmentId = Number(departmentSelect.value);
    if (!Number.isInteger(departmentId) || departmentId < 1) {
      showAlert("info", "اختر القسم أولًا.");
      return;
    }
    localStorage.removeItem(getConversationStorageKey(departmentId));
    showAlert("info", "ستبدأ محادثة جديدة مع سؤالك التالي.");
  });
}
