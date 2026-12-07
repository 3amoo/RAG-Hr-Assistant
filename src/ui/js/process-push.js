// Starts the chained process-and-index workflow for a stored file
// or a full-project reset.
import { processAndPush, initProcessPage } from "./common.js";

export function initProcessPush() {
  initProcessPage({
    submit: processAndPush,
    successSignal: "process_and_push_workflow_ready",
    taskIdKey: "workflow_task_id",
    taskLabel: "معرّف سير العمل",
    successTitle: "تم بدء المعالجة والفهرسة",
    successNote:
      "بدأ سير العمل في الخلفية. عند إعادة بناء المشروع، يظل الفهرس القديم متاحًا حتى تفعيل الفهرس الجديد.",
    allowProjectReset: true,
  });
}