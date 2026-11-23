// Starts background indexing and handles broker failures safely.
import { pushIndex, el, showTaskResult } from "./common.js";

let form;
let resetInput;
let button;
let resultArea;

// Replaces the result area with a single alert.
function showAlert(kind, message) {
  resultArea.replaceChildren(el("div", `alert alert-${kind}`, message));
}

// Replaces the result area with a spinner.
function showLoading() {
  const wrapper = el("div", "alert alert-info");
  wrapper.append(el("span", "spinner"), el("span", "", " جار بدء الفهرسة..."));
  resultArea.replaceChildren(wrapper);
}

// Shows a broker problem with its status code; raw server text stays as plain text.
function showQueueProblem(status, error, detail) {
  const alert = el("div", "alert alert-error");
  alert.append(el("h2", "", "تعذّر بدء الفهرسة"));
  alert.append(el("p", "", "قد تكون قائمة المهام غير متاحة؛ تحقق من RabbitMQ/Redis وحاول مرة أخرى."));
  alert.append(el("p", "", `رمز الحالة: ${status}`));
  if (error) alert.append(el("p", "", error));

  if (detail) {
    const details = el("details");
    details.append(el("summary", "", "تفاصيل الخادم"));
    const code = el("code", "code-block", String(detail));
    code.dir = "ltr";
    details.append(code);
    alert.append(details);
  }
  resultArea.replaceChildren(alert);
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

// Runs one index push request and renders its outcome.
async function runPush() {
  button.disabled = true;
  showLoading();

  const result = await pushIndex({ do_reset: resetInput.checked ? 1 : 0 });

  if (result.status === 0 || result.status >= 500) {
    // This route has no 503 guard; a broker failure may be a 500 or a network error.
    showQueueProblem(result.status, result.error, result.data?.detail);
  } else if (result.error) {
    showAlert("error", result.error);
  } else if (result.data?.signal === "data_push_task_ready") {
    showTaskResult(resultArea, {
      title: "تم بدء الفهرسة",
      taskId: result.data.task_id,
      note: "تم بدء مهمة في الخلفية؛ حدّث صفحة معلومات الفهرس لمتابعة التقدم.",
    });
  } else {
    showUnknownSignal(result.data?.signal);
  }

  button.disabled = false;
}

// Wires up the push form.
export function initPush() {
  form = document.getElementById("push-form");
  resetInput = document.getElementById("push-do-reset");
  button = document.getElementById("push-button");
  resultArea = document.getElementById("push-result");

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    runPush();
  });
}
