// Loads and renders the current index information.
import { getIndexInfo } from "./common.js";

let resultCard;
let refreshButton;
let lastRefreshed;

// Creates a DOM element with an optional class name and text content.
function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

// Replaces the card content with a loading spinner.
function showLoading() {
  const wrapper = el("div", "alert alert-info");
  wrapper.append(el("span", "spinner"), el("span", "", " جار التحميل..."));
  resultCard.replaceChildren(wrapper);
}

// Shows an error message returned by apiFetch.
function showError(message) {
  resultCard.replaceChildren(el("div", "alert alert-error", message));
}

// Shows the empty state when the collection does not exist yet.
function showNoIndex() {
  resultCard.replaceChildren(
    el("div", "alert alert-info", "لا يوجد فهرس لهذا المشروع بعد. ارفع ملفًا ثم شغّل المعالجة والفهرسة لإنشائه.")
  );
}

// Shows the collection details as a key/value list.
function showCollectionInfo(info) {
  const tableInfo = info.table_info ?? {};
  const list = el("dl", "kv");

  list.append(el("dt", "", "اسم الجدول"));
  const tableName = el("dd", "code-block", String(tableInfo.tablename ?? "—"));
  tableName.dir = "ltr";
  list.append(tableName);

  list.append(el("dt", "", "يحتوي فهارس"));
  list.append(el("dd", "", tableInfo.hasindexes ? "نعم" : "لا"));

  list.append(el("dt", "", "عدد السجلات"));
  const count = el("dd", "record-count", String(info.record_count ?? 0));
  count.dir = "ltr";
  list.append(count);

  const card = el("div");
  card.append(el("h2", "", "الفهرس الحالي"), list);
  resultCard.replaceChildren(card);
}

// Shows an unexpected response signal without guessing what it means.
function showUnknownSignal(signal) {
  const alert = el("div", "alert alert-error");
  alert.append(
    el("span", "", "إشارة غير متوقعة من الخادم:"),
    el("code", "code-block", String(signal ?? ""))
  );
  resultCard.replaceChildren(alert);
}

// Updates the visible refresh timestamp.
function updateLastRefreshed() {
  const time = new Intl.DateTimeFormat("ar", {
    dateStyle: "medium",
    timeStyle: "medium",
  }).format(new Date());
  lastRefreshed.textContent = `آخر تحديث: ${time}`;
}

// Runs one request and renders its result.
async function refresh() {
  refreshButton.disabled = true;
  showLoading();

  const result = await getIndexInfo();

  if (result.error) {
    showError(result.error);
  } else if (result.data?.signal === "vectordb_collection_retrieved") {
    const info = result.data.collection_info;
    if (info == null) {
      showNoIndex();
    } else if (typeof info === "object") {
      showCollectionInfo(info);
    } else {
      showUnknownSignal(result.data.signal);
    }
  } else {
    showUnknownSignal(result.data?.signal);
  }

  updateLastRefreshed();
  refreshButton.disabled = false;
}

// Wires up the page elements and performs the first load.
export function initIndexInfo() {
  resultCard = document.getElementById("result-card");
  refreshButton = document.getElementById("refresh-button");
  lastRefreshed = document.getElementById("last-refreshed");

  refreshButton.addEventListener("click", refresh);
  refresh();
}
