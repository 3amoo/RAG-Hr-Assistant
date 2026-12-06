// Shared settings and API helpers for every UI page.
// Settings live in sessionStorage only, so they disappear when the tab closes.

// Reads settings from sessionStorage with safe defaults.
export function getSettings() {
  const storedBase = sessionStorage.getItem("apiBase");
  const storedKey = sessionStorage.getItem("apiKey");
  const storedProjectId = sessionStorage.getItem("projectId");

  const apiBase = (storedBase || window.location.origin).replace(/\/+$/, "");
  const apiKey = storedKey || "";

  const parsedId = Number.parseInt(storedProjectId ?? "1", 10);
  const projectId = Number.isInteger(parsedId) && parsedId >= 1 ? parsedId : 1;

  return { apiBase, apiKey, projectId };
}

// Saves settings to sessionStorage after normalising the base URL and project id.
export function saveSettings({ apiBase, apiKey, projectId } = {}) {
  const current = getSettings();

  const base = String(apiBase ?? current.apiBase).trim().replace(/\/+$/, "") || window.location.origin;
  const key = String(apiKey ?? current.apiKey).trim();
  const parsedId = Number.parseInt(projectId ?? current.projectId, 10);
  const safeId = Number.isInteger(parsedId) && parsedId >= 1 ? parsedId : 1;

  const settings = { apiBase: base, apiKey: key, projectId: safeId };
  sessionStorage.setItem("apiBase", settings.apiBase);
  sessionStorage.setItem("apiKey", settings.apiKey);
  sessionStorage.setItem("projectId", String(settings.projectId));
  return settings;
}

// Sends a request and always resolves to { ok, status, data, error }.
export async function apiFetch(path, options = {}) {
  const { apiBase, apiKey } = getSettings();
  const headers = {};
  if (apiKey) headers["X-API-Key"] = apiKey;

  let body;
  if (options.json !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(options.json);
  } else if (options.formData) {
    body = options.formData;
  }

  let response;
  try {
    response = await fetch(`${apiBase}${path}`, {
      method: options.method || (body !== undefined ? "POST" : "GET"),
      headers,
      body,
    });
  } catch (error) {
    return { ok: false, status: 0, data: null, error: "تعذر الاتصال بالخادم." };
  }

  let data = null;
  let parseError = null;
  try {
    data = await response.json();
  } catch (error) {
    parseError = "استجابة الخادم لم تكن بصيغة JSON.";
  }

  let error = null;
  if (!response.ok) {
    if (response.status === 401) error = "مفتاح الواجهة غير صالح أو مفقود.";
    else if (response.status === 503) error = "قائمة المهام غير متاحة؛ حاول مرة أخرى لاحقًا.";
    else if (response.status >= 500) error = "حدث خطأ في الخادم.";
    else error = parseError || "فشل الطلب.";
  } else {
    error = parseError;
  }

  return { ok: response.ok, status: response.status, data, error };
}

// GET /api/v1/ — public connection check.
export function checkServer() {
  return apiFetch("/api/v1/");
}

// GET /api/v1/nlp/index/info/{project_id}
export function getIndexInfo() {
  return apiFetch(`/api/v1/nlp/index/info/${getSettings().projectId}`);
}

// POST /api/v1/nlp/index/search/{project_id}
export function search(text, limit = 5, departmentId) {
  return apiFetch(`/api/v1/nlp/index/search/${getSettings().projectId}`, {
    method: "POST",
    json: { text, limit, department_id: Number(departmentId) },
  });
}

// POST /api/v1/nlp/index/answer/{project_id}
export function answer(text, limit = 5, departmentId, conversationId = null) {
  return apiFetch(`/api/v1/nlp/index/answer/${getSettings().projectId}`, {
    method: "POST",
    json: {
      text,
      limit,
      department_id: Number(departmentId),
      conversation_id: conversationId,
    },
  });
}

export function getDepartments() {
  return apiFetch("/api/v1/data/departments");
}

export async function populateDepartmentSelect(
  selectElement,
  { includeGeneral = false } = {}
) {
  selectElement.replaceChildren(new Option("اختر القسم", ""));

  const result = await getDepartments();
  if (!result.ok || !Array.isArray(result.data?.departments)) {
    selectElement.replaceChildren(new Option("تعذر تحميل الأقسام", ""));
    return false;
  }

  for (const department of result.data.departments) {
    selectElement.add(
      new Option(department.name, String(department.department_id))
    );
  }

  if (includeGeneral) {
    selectElement.add(new Option("عام — مشترك بين كل الأقسام", "general"));
  }

  return true;
}

// POST /api/v1/data/upload/{project_id} — multipart field "file".
export function uploadFile(
  file,
  {
    departmentId = null,
    isGeneral = false,
    docType = "",
    effectiveDate = "",
    language = "auto",
  } = {}
) {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("is_general", String(isGeneral));
  formData.append("language", language);

  if (departmentId !== null) {
    formData.append("department_id", String(departmentId));
  }

  if (docType.trim()) {
    formData.append("doc_type", docType.trim());
  }

  if (effectiveDate) {
    formData.append("effective_date", effectiveDate);
  }

  return apiFetch(`/api/v1/data/upload/${getSettings().projectId}`, {
    method: "POST",
    formData,
  });
}

// POST /api/v1/data/process/{project_id}
export function processFile(body) {
  return apiFetch(`/api/v1/data/process/${getSettings().projectId}`, {
    method: "POST",
    json: body,
  });
}

// POST /api/v1/data/process-and-push/{project_id}
export function processAndPush(body) {
  return apiFetch(`/api/v1/data/process-and-push/${getSettings().projectId}`, {
    method: "POST",
    json: body,
  });
}

// POST /api/v1/nlp/index/push/{project_id}
export function pushIndex(body) {
  return apiFetch(`/api/v1/nlp/index/push/${getSettings().projectId}`, {
    method: "POST",
    json: body,
  });
}

// Creates a DOM element using textContent only, never innerHTML.
export function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

// Adds a Copy button that writes the given text to the clipboard.
export function addCopyButton(row, text) {
  const button = el("button", "btn btn-secondary", "نسخ");
  button.type = "button";
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(text);
      button.textContent = "تم النسخ";
    } catch (error) {
      button.textContent = "تعذّر النسخ";
    }
  });
  row.append(button);
}

// Shows a started task id with Copy and a link to the index-info page.
export function showTaskResult(container, {
  title,
  taskId,
  taskLabel = "معرّف المهمة",
  note = "",
  linkText = "عرض معلومات الفهرس",
}) {
  const id = String(taskId ?? "");
  const alert = el("div", "alert alert-success");
  alert.append(el("h2", "", title));

  const list = el("dl", "kv");
  list.append(el("dt", "", taskLabel));
  const copyRow = el("div", "copy-row");
  const code = el("code", "code-block", id);
  code.dir = "ltr";
  copyRow.append(code);
  addCopyButton(copyRow, id);
  const cell = el("dd");
  cell.append(copyRow);
  list.append(cell);
  alert.append(list);

  if (note) alert.append(el("p", "", note));

  const actions = el("div", "alert__actions");
  const link = el("a", "btn btn-secondary", linkText);
  link.href = "index-info.html";
  actions.append(link);
  alert.append(actions);

  container.replaceChildren(alert);
}

// Explains a task-queue outage without leaking a middleware traceback.
export function showQueueUnavailable(container, detail) {
  const alert = el("div", "alert alert-error");
  alert.append(el("p", "", "قائمة المهام غير متاحة؛ تحقق من RabbitMQ/Redis وحاول مرة أخرى."));
  if (detail) {
    const code = el("code", "code-block", String(detail));
    code.dir = "ltr";
    alert.append(code);
  }
  container.replaceChildren(alert);
}

const PROCESS_SIGNAL_ERRORS = {
  processing_failed: "فشلت معالجة الملف.",
  not_found_files: "لم يتم العثور على ملفات للمشروع.",
  no_file_found_with_this_id: "لا يوجد ملف بهذا المعرّف في المشروع.",
  project_not_found: "المشروع غير موجود.",
};

// Wires up the shared process / process-and-push form and renders its outcome.
export function initProcessPage({
  submit,
  successSignal,
  taskIdKey,
  successTitle,
  successNote,
  taskLabel,
  allowProjectReset = false,
}) {
  const form = document.getElementById("process-form");
  const fileInput = document.getElementById("process-file-id");
  const chunkInput = document.getElementById("process-chunk-size");
  const overlapInput = document.getElementById("process-overlap-size");
  const resetInput = document.getElementById("process-do-reset");
  const button = document.getElementById("process-button");
  const resultArea = document.getElementById("process-result");

  const storedFileId = sessionStorage.getItem("lastFileId");
  if (storedFileId) fileInput.value = storedFileId;

  if (resetInput && allowProjectReset) {
    const syncResetMode = () => {
      if (resetInput.checked) {
        fileInput.value = "";
        fileInput.disabled = true;
      } else {
        fileInput.disabled = false;
      }
    };

    resetInput.addEventListener("change", syncResetMode);
    syncResetMode();
  }

  function showAlert(kind, message) {
    resultArea.replaceChildren(el("div", `alert alert-${kind}`, message));
  }

  function showLoading() {
    const wrapper = el("div", "alert alert-info");
    wrapper.append(el("span", "spinner"), el("span", "", " جار بدء المهمة..."));
    resultArea.replaceChildren(wrapper);
  }

  function showUnknownSignal(signal) {
    const alert = el("div", "alert alert-error");
    alert.append(
      el("span", "", "إشارة غير متوقعة من الخادم:"),
      el("code", "code-block", String(signal ?? ""))
    );
    resultArea.replaceChildren(alert);
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();

    const fileId = fileInput.value.trim();
    const isReset = allowProjectReset && Boolean(resetInput?.checked);
    const chunkSize = Number.parseInt(chunkInput.value, 10);
    const overlapSize = Number.parseInt(overlapInput.value, 10);

    if (!isReset && !fileId) {
      showAlert("info", "أدخل معرّف الملف أولًا.");
      return;
    }

    if (
      isReset &&
      !window.confirm(
        "سيتم إعادة معالجة جميع ملفات المشروع وبناء فهرس جديد. هل تريد المتابعة؟"
      )
    ) {
      return;
    }
    if (!Number.isInteger(chunkSize) || chunkSize < 1) {
      showAlert("error", "حجم المقطع يجب أن يكون رقمًا صحيحًا أكبر من صفر.");
      return;
    }
    if (!Number.isInteger(overlapSize) || overlapSize < 0) {
      showAlert("error", "حجم التداخل يجب أن يكون رقمًا صحيحًا ليس سالبًا.");
      return;
    }
    if (overlapSize >= chunkSize) {
      showAlert("error", "يجب أن يكون حجم التداخل أصغر من حجم المقطع.");
      return;
    }

    button.disabled = true;
    showLoading();

    const payload = {
      chunk_size: chunkSize,
      overlap_size: overlapSize,
      do_reset: isReset ? 1 : 0,
    };

    if (!isReset) {
      payload.file_id = fileId;
    }

    const result = await submit(payload);

    if (result.status === 503) {
      showQueueUnavailable(resultArea, result.data?.detail);
    } else if (result.error) {
      showAlert("error", result.error);
    } else if (result.data?.signal === successSignal) {
      showTaskResult(resultArea, {
        title: successTitle,
        taskId: result.data[taskIdKey],
        taskLabel,
        note: successNote,
      });
    } else if (PROCESS_SIGNAL_ERRORS[result.data?.signal]) {
      showAlert("error", PROCESS_SIGNAL_ERRORS[result.data.signal]);
    } else {
      showUnknownSignal(result.data?.signal);
    }

    button.disabled = false;
  });
}

const CHROME_PAGES = [
  { name: "home", href: "index.html", label: "الرئيسية" },
  { name: "ask", href: "ask.html", label: "اسأل" },
  { name: "search", href: "search.html", label: "بحث" },
  { name: "index-info", href: "index-info.html", label: "معلومات الفهرس" },
  { name: "upload", href: "upload.html", label: "رفع ملف" },
  { name: "process", href: "process.html", label: "معالجة" },
  { name: "process-push", href: "process-push.html", label: "معالجة وفهرسة" },
  { name: "push", href: "push.html", label: "فهرسة" },
];

// Creates a DOM element with an optional class name and text content.
function createElement(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

// Applies one of the three badge states to the connection indicator.
function setBadgeState(badge, state, text) {
  badge.className = `badge badge-${state}`;
  badge.textContent = text;
}

// Injects the shared settings bar and navigation, then checks the server.
export function renderChrome(activePageName) {
  if (document.getElementById("app-chrome")) return;

  const settings = getSettings();

  const apiBaseInput = createElement("input");
  apiBaseInput.type = "text";
  apiBaseInput.dir = "ltr";
  apiBaseInput.value = settings.apiBase;
  apiBaseInput.autocomplete = "off";
  apiBaseInput.spellcheck = false;

  const apiKeyInput = createElement("input");
  apiKeyInput.type = "password";
  apiKeyInput.placeholder = "X-API-Key";
  apiKeyInput.autocomplete = "off";

  const projectIdInput = createElement("input");
  projectIdInput.type = "number";
  projectIdInput.dir = "ltr";
  projectIdInput.min = "1";
  projectIdInput.value = String(settings.projectId);

  const baseField = createElement("label", "field", "عنوان الخادم");
  baseField.append(apiBaseInput);

  const keyField = createElement("label", "field", "مفتاح الواجهة");
  keyField.append(
    apiKeyInput,
    createElement("small", "settings-hint", "يمكن تركه فارغًا إذا كان المخول معطلاً على الخادم.")
  );

  const projectField = createElement("label", "field", "رقم المشروع");
  projectField.append(projectIdInput);

  const saveButton = createElement("button", "btn btn-primary", "حفظ");
  saveButton.type = "button";

  const badge = createElement("span", "badge badge-info", "جار التحقق...");
  badge.id = "connection-badge";
  badge.setAttribute("role", "status");

  const actions = createElement("div", "settings-bar__actions");
  actions.append(saveButton, badge);

  const grid = createElement("div", "settings-bar__grid");
  grid.append(baseField, keyField, projectField, actions);

  const note = createElement(
    "p",
    "settings-note",
    "فحص الاتصال عبر /api/v1/ عام، ولا يعني أن مفتاح الواجهة صالح؛ تظهر مشاكل المفتاح كخطأ 401 في الصفحات."
  );

  const settingsInner = createElement("div", "page");
  settingsInner.append(grid, note);

  const settingsBar = createElement("header", "settings-bar");
  settingsBar.id = "app-chrome";
  settingsBar.append(settingsInner);

  const nav = createElement("nav", "nav");
  nav.setAttribute("aria-label", "التنقل الرئيسي");
  const navInner = createElement("div", "page");
  const list = createElement("ul");

  for (const page of CHROME_PAGES) {
    const item = createElement("li");
    const isActive = page.name === activePageName;
    const link = createElement("a", isActive ? "active" : "", page.label);
    link.href = page.href;
    if (isActive) link.setAttribute("aria-current", "page");
    item.append(link);
    list.append(item);
  }

  navInner.append(list);
  nav.append(navInner);

  async function refreshConnection() {
    setBadgeState(badge, "info", "جار التحقق...");
    const result = await checkServer();
    if (result.ok && result.data && result.error === null) {
      const name = result.data.app_name ?? "";
      const version = result.data.app_version ?? "";
      setBadgeState(badge, "success", `متصل · ${name} ${version}`.trim());
    } else {
      setBadgeState(badge, "error", "غير متصل بالخادم");
    }
  }

  saveButton.addEventListener("click", () => {
    saveSettings({
      apiBase: apiBaseInput.value,
      apiKey: apiKeyInput.value,
      projectId: projectIdInput.value,
    });
    refreshConnection();
  });

  document.body.prepend(settingsBar, nav);
  refreshConnection();
}
