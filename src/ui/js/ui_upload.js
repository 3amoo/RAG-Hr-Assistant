// Handles file upload and keeps the stored file id for the process pages.
import { uploadFile, populateDepartmentSelect } from "./common.js";

let form;
let fileInput;
let fileInfo;
let submitButton;
let resultArea;
let departmentSelect;
let docTypeInput;
let effectiveDateInput;
let languageSelect;

// Creates a DOM element with an optional class name and text content.
function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

// Formats a byte count for display; type and size limits come from the server.
function formatSize(bytes) {
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

// Shows the selected file name and size.
function updateFileInfo() {
  const file = fileInput.files?.[0];
  if (!file) {
    fileInfo.textContent = "لم يتم اختيار ملف.";
    return;
  }
  fileInfo.textContent = `${file.name} · ${formatSize(file.size)}`;
}

// Replaces the result area with a spinner.
function showLoading() {
  const wrapper = el("div", "alert alert-info");
  wrapper.append(el("span", "spinner"), el("span", "", " جار الرفع..."));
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

// Adds a Copy button next to the stored file id.
function addCopyButton(row, fileId) {
  const button = el("button", "btn btn-secondary", "نسخ");
  button.type = "button";
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(fileId);
      button.textContent = "تم النسخ";
    } catch (error) {
      button.textContent = "تعذّر النسخ";
    }
  });
  row.append(button);
}

// Shows the stored file id and links to the pages that consume it.
function showSuccess(data) {
  const fileId = String(data.file_id ?? "");
  sessionStorage.setItem("lastFileId", fileId);

  const alert = el("div", "alert alert-success");
  alert.append(el("h2", "", "تم رفع الملف"));

  const list = el("dl", "kv");
  list.append(el("dt", "", "معرّف الملف"));

  const copyRow = el("div", "copy-row");
  const code = el("code", "code-block", fileId);
  code.dir = "ltr";
  copyRow.append(code);
  addCopyButton(copyRow, fileId);
  const fileCell = el("dd");
  fileCell.append(copyRow);
  list.append(fileCell);

  list.append(el("dt", "", "معرّف الأصل"));
  const assetId = el("dd", "", String(data.asset_id ?? ""));
  assetId.dir = "ltr";
  list.append(assetId);
  alert.append(list);

  const actions = el("div", "alert__actions");
  const processLink = el("a", "btn btn-primary", "معالجة الملف");
  processLink.href = "process.html";
  const workflowLink = el("a", "btn btn-secondary", "معالجة وفهرسة");
  workflowLink.href = "process-push.html";
  actions.append(processLink, workflowLink);
  alert.append(actions);

  resultArea.replaceChildren(alert);
}

// Runs one upload request and renders its outcome.
async function runUpload() {
  const file = fileInput.files?.[0];
  if (!file) {
    showAlert("info", "اختر ملفًا أولًا.");
    return;
  }

  const selectedScope = departmentSelect?.value || "";
  if (!selectedScope) {
    showAlert("info", "اختر قسمًا أو الخيار العام.");
    return;
  }
  const isGeneral = selectedScope === "general";
  const departmentId = isGeneral ? null : Number(selectedScope);
  if (!isGeneral && (!Number.isInteger(departmentId) || departmentId < 1)) {
    showAlert("error", "القسم المحدد غير صالح.");
    return;
  }

  submitButton.disabled = true;
  showLoading();

  const result = await uploadFile(file, {
    departmentId,
    isGeneral,
    docType: docTypeInput?.value || "",
    effectiveDate: effectiveDateInput?.value || "",
    language: languageSelect?.value || "auto",
  });

  if (result.error) {
    showAlert("error", result.error);
  } else if (result.data?.signal === "file_upload_success") {
    showSuccess(result.data);
  } else if (result.data?.signal === "file_type_not_supported") {
    showAlert("error", "نوع الملف غير مدعوم.");
  } else if (result.data?.signal === "file_size_exceeded") {
    showAlert("error", "حجم الملف كبير جدًا.");
  } else if (result.data?.signal === "file_upload_failed") {
    showAlert("error", "فشل رفع الملف، حاول مرة أخرى.");
  } else {
    showUnknownSignal(result.data?.signal);
  }

  submitButton.disabled = false;
}

// Wires up the form and the selected-file preview.
export async function initUpload() {
  form = document.getElementById("upload-form");
  fileInput = document.getElementById("upload-file");
  fileInfo = document.getElementById("file-info");
  submitButton = document.getElementById("upload-button");
  resultArea = document.getElementById("upload-result");
  departmentSelect = document.getElementById("upload-department");
  docTypeInput = document.getElementById("upload-doc-type");
  effectiveDateInput = document.getElementById("upload-effective-date");
  languageSelect = document.getElementById("upload-language");

  submitButton.disabled = true;
  const departmentsLoaded = departmentSelect
    ? await populateDepartmentSelect(departmentSelect, { includeGeneral: true })
    : true;
  if (departmentSelect && !departmentsLoaded) {
    showAlert("error", "تعذر تحميل الأقسام. الرفع معطل حتى تختار قسمًا صالحًا.");
  }
  submitButton.disabled = Boolean(departmentSelect) && !departmentsLoaded;

  updateFileInfo();
  fileInput.addEventListener("change", updateFileInfo);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    runUpload();
  });
}
