// Starts the chained process-and-index workflow for a stored file.
import { processAndPush, initProcessPage } from "./common.js";

// Wires the shared process form to the process-and-push endpoint.
export function initProcessPush() {
  initProcessPage({
    submit: processAndPush,
    successSignal: "process_and_push_workflow_ready",
    taskIdKey: "workflow_task_id",
    taskLabel: "معرّف سير العمل",
    successTitle: "تم بدء المعالجة والفهرسة",
    successNote: "بدأ سير عمل في الخلفية؛ قد يستغرق الفهرس وقتًا حتى يمتلئ. حدّث صفحة معلومات الفهرس لمتابعة نمو عدد السجلات.",
  });
}
