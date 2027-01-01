import { useId, useRef, useState } from "react";
import { fileSize } from "../features/files/FileUpload";
import { acceptedUploads, archiveType, uploadProblem } from "../features/files/uploadOriginal";
import { Icon } from "../shared/Icon";
import { stageFile, type StagedFile } from "./researchStart";

export function StartFiles({
  files,
  update,
  disabled,
  question,
  web,
  pending,
}: {
  files: StagedFile[];
  update: (files: StagedFile[]) => void;
  disabled: boolean;
  question: boolean;
  web: boolean;
  pending: boolean;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [error, setError] = useState("");
  const [replacing, setReplacing] = useState<string>();
  const help = useId();
  const pick = (id?: string) => {
    setReplacing(id);
    if (!input.current) return;
    input.current.multiple = !id;
    input.current.click();
  };
  return (
    <div className="picker-materials">
      <input
        hidden
        ref={input}
        type="file"
        accept={acceptedUploads}
        aria-label="选择研究文件"
        disabled={disabled}
        onChange={(event) => {
          const choices = [...(event.currentTarget.files ?? [])];
          event.currentTarget.value = "";
          const problem = choices.find(uploadProblem);
          if (problem) {
            setError(
              problem.name +
                "　" +
                uploadProblem(problem) +
                (choices.length > 1 ? "本次选择未加入。" : ""),
            );
            return;
          }
          if (!choices.length || disabled) return;
          const [file] = choices;
          const original = replacing && files.find((f) => f.operation === replacing);
          if (original && (original.name !== file.name || original.size !== file.size)) {
            setError("请重新选择同一份文件。如需换成别的文件，请先移除这一项。");
            return;
          }
          setError("");
          update(
            original
              ? files.map((f) => (original === f ? { ...f, file, error: undefined } : f))
              : [...files, ...choices.map(stageFile)],
          );
        }}
      />
      <div className="picker-add">
        <button type="button" disabled={disabled} onClick={() => pick()} aria-describedby={help}>
          <Icon name="clip" size={16} />
          {files.length ? "继续添加" : "添加材料"}
        </button>
        <small id={help}>
          {!files.length
            ? "表格、文献或项目包（ZIP、TAR、TAR.GZ、TGZ），也可以只带材料开始。"
            : question
              ? "提交时上传文件，随问题交给助手。"
              : "开始时上传文件，先看材料，不向助手提问。"}
        </small>
      </div>
      {error && <small role="alert">{error}</small>}
      {!!files.length && (
        <ul>
          {files.map((entry, index) => {
            const known = !!entry.saved;
            const archive = archiveType(entry.name);
            const ordinal = files.slice(0, index + 1).filter((f) => f.name === entry.name).length;
            const name =
              entry.name +
              (files.filter((f) => f.name === entry.name).length > 1
                ? "　第 " + ordinal + " 份"
                : "");
            return (
              <li key={entry.operation}>
                <span>
                  <strong>{name}</strong>
                  <small>
                    {fileSize(entry.size)}
                    {known
                      ? archive ? "　已保存完整项目" : "　已登记"
                      : !entry.file
                        ? "　需重新选择"
                        : !entry.error && !pending
                          ? "　尚未上传"
                          : ""}
                  </small>
                </span>
                {!entry.file && !known ? (
                  <button type="button" disabled={disabled} onClick={() => pick(entry.operation)}>
                    重新选择
                  </button>
                ) : (
                  !pending && (
                    <select
                      aria-label={name + "的用途"}
                      disabled={disabled}
                      value={entry.purpose}
                      onChange={(event) =>
                        update(
                          files.map((f) =>
                            f === entry
                              ? { ...entry, purpose: event.target.value as StagedFile["purpose"] }
                              : f,
                          ),
                        )
                      }
                    >
                      {archive && <option value="auto">按类型分配</option>}
                      <option value="data">研究数据</option>
                      <option value="literature">参考文献</option>
                    </select>
                  )
                )}
                {!known && (
                  <button
                    type="button"
                    disabled={disabled}
                    aria-label={"移除 " + name}
                    onClick={() => {
                      setError("");
                      update(files.filter((f) => f !== entry));
                    }}
                  >
                    <Icon name="close" size={15} />
                  </button>
                )}
                {entry.error && <small role="alert">{entry.error}</small>}
              </li>
            );
          })}
        </ul>
      )}
      {files.some((f) => archiveType(f.name)) && (
        <small>项目包会保留原包和目录。可在项目副本上修改文件，上传不会运行脚本。</small>
      )}
      {files.some((f) => (archiveType(f.name) || /\.pdf$/i.test(f.name)) && f.purpose !== "data") && (
        <small>
          {web
            ? "开启网页搜索时，文献 PDF 可用题名或书号向外部书目库查询，不发送正文。"
            : "文献 PDF 的书目信息仅从文件中读取。"}
        </small>
      )}
    </div>
  );
}
