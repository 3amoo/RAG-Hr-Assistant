// Starts background processing for a stored file.
import { processFile, initProcessPage } from "./common.js";

// Wires the shared process form to the process endpoint.
export function initProcess() {
  initProcessPage({
    submit: processFile,
    successSignal: "processing_success",
    taskIdKey: "task_id",
    successTitle: "تم بدء المعالجة",
    successNote: "تم بدء مهمة في الخلفية فقط، ولا توجد صفحة لعرض حالتها. تابع عدد السجلات في معلومات الفهرس.",
  });
}
