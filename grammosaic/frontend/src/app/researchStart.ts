import { operationId, request, type Research } from "../shared/api/client";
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
) {
  let plan = start;
  const record = (patch: Partial<ResearchStart>) => {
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
    if (create.start_discussion) return study;
    record({ id: study.id });
  }
  const root = "/researches/" + plan.id;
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
          (create.question ? "问题还没有发送。" : ""),
      );
    if (plan.files.some((f) => !f.saved))
      throw new Error(
        "研究已创建。请重试或移除未确认的文件。" + (create.question ? "问题还没有发送。" : ""),
      );
    if (skipped && create.question)
      throw new Error("压缩包中有文件未能导入。请确认是否仅用已登记的材料提问。");
    status("正在确认已登记的材料");
    const study = await request<Research>(root);
    const refs = plan.files.flatMap((f) => f.saved ?? []);
    if (refs.some((ref) => !selectedFile(ref, study.files ?? [])))
      throw new Error("这项研究的文件已变化，未发送问题。请在材料架核对原件。");
    if (!create.question) return study;
    record({
      submission: {
        operation_id: operationId(),
        expected_version: study.version,
        question: create.question,
        origin: "initial_question",
        kind: "assistant",
        references: refs,
        reading_cleared: false,
      },
    });
  }
  status("正在确认助手已收到问题");
  await request(root + "/tasks", { method: "POST", body: JSON.stringify(plan.submission) });
  return request<Research>(root);
}
