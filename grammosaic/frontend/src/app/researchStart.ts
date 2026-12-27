import { ApiError, operationId, request, type Research } from "../shared/api/client";
import type { components } from "../shared/api/generated";
import type { UploadPurpose } from "../shared/api/files";
import {
  fileReference,
  selectedFile,
  type UploadReference,
} from "../features/files/discussionFiles";
import { uploadOriginal, uploadPurpose } from "../features/files/uploadOriginal";

export type StagedFile = {
  operation: string;
  name: string;
  size: number;
  purpose: UploadPurpose;
  file?: File;
  saved?: UploadReference[];
  skipped?: number;
  error?: string;
};

export function stageFile(file: File): StagedFile {
  return {
    file,
    name: file.name,
    size: file.size,
    purpose: uploadPurpose(file),
    operation: operationId(),
  };
}

export type ResearchStart = {
  create: {
    operation_id: string;
    question: string;
    title?: string;
    web_search_enabled: boolean;
    start_discussion: boolean;
  };
  files: StagedFile[];
  id?: string;
  retry?: { question: string; version?: number; web?: boolean };
  submission?: components["schemas"]["StartTask"];
};

export function startRequest(question: string, web: boolean, files: StagedFile[]): ResearchStart {
  return {
    create: {
      operation_id: operationId(),
      question: question.trim(),
      web_search_enabled: web,
      start_discussion: !files.length && !!question.trim(),
      ...(!question.trim() && files.length ? { title: files[0].name.slice(0, 200) } : {}),
    },
    files,
  };
}

/** Each write keeps its original operation and body until its receipt is confirmed.
 * A file-only visit ends at the saved material. Retrying never recreates the study. */
export async function beginResearch(
  start: ResearchStart,
  save: (step: ResearchStart) => void,
  status: (message: string) => void,
  session?: AbortSignal,
) {
  session?.throwIfAborted();
  let plan = start;
  // A late upload receipt belongs to the account that initiated it. Never
  // start a later upload or submit the first question under another login.
  const record = (patch: Partial<ResearchStart>) => {
    session?.throwIfAborted();
    plan = { ...plan, ...patch };
    save(plan);
  };
  const { create } = start;
  if (!plan.id) {
    status("正在创建研究");
    save(plan);
    const study = await request<Research>("/researches", {
      method: "POST",
      body: JSON.stringify(create),
    });
    session?.throwIfAborted();
    if (create.start_discussion || (!create.question && !start.files.length)) return study;
    record({ id: study.id });
  }
  const root = "/researches/" + plan.id;
  const question = plan.retry?.question.trim() ?? create.question;
  const review = (study: Research) => {
    record({ retry: { question, version: study.version, web: study.web_search_enabled } });
    throw new Error("研究已变化，问题尚未发送。请核对当前设置和材料后再提问。");
  };
  if (!plan.submission) {
    let skipped = 0;
    for (const [i, file] of plan.files.entries()) {
      if (file.saved || !file.file) continue;
      status("正在保存 " + file.name);
      let next: StagedFile;
      try {
        const receipt = await uploadOriginal(plan.id!, file.file, file.purpose, file.operation);
        if (!receipt.files.length) throw new Error("没有可登记的文件。");
        const count = receipt.archive?.skipped?.length ?? 0;
        skipped += count;
        next = {
          ...file,
          file: undefined,
          error: undefined,
          saved: receipt.files.map((f) => fileReference(f)),
          skipped: count,
        };
      } catch (cause) {
        next = { ...file, error: (cause as Error).message || "上传没有得到确认。" };
      }
      record({ files: plan.files.map((old, j) => (j === i ? next : old)) });
    }
    if (plan.files.some((f) => !f.saved && !f.file))
      throw new Error(
        "研究已创建。请重新选择待上传的文件，或移除不需要的文件。" +
          (question ? "问题还没有发送。" : ""),
      );
    if (plan.files.some((f) => !f.saved))
      throw new Error(
        "研究已创建。请重试或移除未确认的文件。" + (question ? "问题还没有发送。" : ""),
      );
    if (skipped && question)
      throw new Error("压缩包中有文件未能导入。请确认是否仅用已登记的材料提问。");
    status("正在确认已登记的材料");
    const study = await request<Research>(root);
    session?.throwIfAborted();
    const refs = plan.files.flatMap((f) => f.saved ?? []);
    if (refs.some((ref) => !selectedFile(ref, study.files ?? [])))
      throw new Error("这项研究的文件已变化，未发送问题。请在“全部材料”的“文件”中核对原件。");
    if (!question) return study;
    if ((plan.retry && plan.retry.version !== study.version) ||
        study.web_search_enabled !== (plan.retry?.web ?? create.web_search_enabled))
      review(study);
    record({
      submission: {
        operation_id: operationId(),
        expected_version: study.version,
        question,
        origin: "initial_question",
        kind: "assistant",
        references: refs,
        reading_cleared: false,
      },
    });
  }
  status("正在确认助手已收到问题");
  try {
    await request(root + "/tasks", { method: "POST", body: JSON.stringify(plan.submission) });
  } catch (error) {
    if (!(error instanceof ApiError && error.status === 409 && error.code === "research_version_changed"))
      throw error;
    // The service checked the operation receipt before rejecting this version.
    // Unlock even if the follow-up read is interrupted.
    record({ submission: undefined, retry: { question } });
    session?.throwIfAborted();
    review(await request<Research>(root));
  }
  session?.throwIfAborted();
  return request<Research>(root);
}
