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

// The answer area follows the language of the question (same rule as the server).
let currentLang = "ar";

const STRINGS = {
  ar: {
    loading: " جار الإجابة...",
    answer: "الإجابة",
    supported: "مدعومة بالنصوص",
    lowConfidence: "ثقة منخفضة",
    limitedBadge: "إجابة بقيد",
    limitedNote: "المستندات لا تحدد قيمة أو حكمًا محددًا لهذا السؤال. تُظهر الإجابة ما تنص عليه المستندات فقط؛ راجع الاقتباسات.",
    citations: "الاقتباسات",
    citation: "اقتباس",
    file: "اسم الملف",
    docType: "نوع المستند",
    page: "الصفحة",
    section: "القسم",
    effectiveDate: "تاريخ السريان",
    language: "اللغة",
    refusedTitle: "لم أتمكن من الإجابة",
    refusedBody: "لم أجد ما يكفي من معلومات ذات صلة في المستندات. جرّب إعادة صياغة السؤال أو رفع مستند ذي صلة.",
  },
  en: {
    loading: " Answering...",
    answer: "Answer",
    supported: "Supported by the documents",
    lowConfidence: "Low confidence",
    limitedBadge: "Answer with a limitation",
    limitedNote: "The documents do not set a specific value or rule for this question. The answer shows only what the documents state; check the citations.",
    citations: "Citations",
    citation: "Citation",
    file: "File name",
    docType: "Document type",
    page: "Page",
    section: "Section",
    effectiveDate: "Effective date",
    language: "Language",
    refusedTitle: "I couldn't answer",
    refusedBody: "I couldn't find enough relevant information in the documents. Try rephrasing the question or uploading a relevant document.",
  },
};

// Translates a UI string for the current answer language.
function t(key) {
  return STRINGS[currentLang][key];
}

// Same rule as the server: any Arabic letter means an Arabic question.
function detectLang(text) {
  return /[\u0600-\u06FF]/.test(text) ? "ar" : "en";
}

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
  wrapper.append(el("span", "spinner"), el("span", "", t("loading")));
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
    el("span", "badge badge-info", `${t("citation")} ${index}`),
    el("code", "code-block", formatScore(item.score))
  );

  const meta = el("dl", "kv");
  addMetaRow(meta, t("file"), item.asset_name, false);
  addMetaRow(meta, t("docType"), item.doc_type, false);
  addMetaRow(meta, t("page"), item.page, true);
  addMetaRow(meta, t("section"), item.section, false);
  addMetaRow(meta, t("effectiveDate"), item.effective_date, false);
  addMetaRow(meta, t("language"), item.language, false);

  const quote = el("blockquote", "citation-card__quote", String(item.quote ?? ""));
  quote.dir = "auto";

  card.append(head, meta, quote);
  return card;
}

// Renders an answer card with a status badge, an optional note, and citations.
function renderAnswerCard(data, badgeClass, badgeText, note) {
  const card = el("div", "answer-card");
  const head = el("div", "answer-card__head");
  head.append(el("h2", "", t("answer")));
  head.append(el("span", `badge ${badgeClass}`, badgeText));

  const text = el("p", "answer-card__text", String(data.answer ?? ""));
  text.dir = "auto";
  card.append(head, text);

  if (note) card.append(el("p", "settings-hint", note));

  const citations = Array.isArray(data.citations) ? data.citations : [];
  if (citations.length > 0) {
    card.append(el("h3", "", t("citations")));
    const list = el("ol", "result-list");
    citations.forEach((item, index) => list.append(createCitation(item, index + 1)));
    card.append(list);
  }

  resultArea.replaceChildren(card);
}

// Shows the answer, its confidence badge, and any cited sources.
function showSuccess(data) {
  const lowConfidence = Boolean(data.low_confidence);
  renderAnswerCard(
    data,
    lowConfidence ? "badge-warning" : "badge-success",
    lowConfidence ? t("lowConfidence") : t("supported")
  );
}

// Shows what the documents say when they do not give a specific value.
function showLimited(data) {
  renderAnswerCard(data, "badge-info", t("limitedBadge"), t("limitedNote"));
}

// Shows a distinct refusal state without exposing scoring internals.
function showRefused() {
  const box = el("div", "alert alert-warning");
  box.append(el("h2", "", t("refusedTitle")), el("p", "", t("refusedBody")));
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

  currentLang = detectLang(text);
  resultArea.dir = currentLang === "ar" ? "rtl" : "ltr";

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
    } else if (result.data?.answer_status === "limited") {
      showLimited(result.data);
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
