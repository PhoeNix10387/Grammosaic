import { useEffect, useState } from "react";
import { operationId } from "../../shared/api/client";
import {
  relationshipApi,
  type RelationshipJob,
  type RelationshipResult,
} from "../../shared/api/relationships";

export function LocalESSControl({
  research,
  result,
  onRead,
}: {
  research: string;
  result: RelationshipResult;
  onRead: (value: RelationshipResult) => void;
}) {
  const [job, setJob] = useState<RelationshipJob>();
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const { id, run_id: run, value } = result;
  const inputId = value.input.input_id;
  const resultId = value.result_id;
  const saved = value.ess && "version" in value.ess;

  useEffect(() => {
    if (saved) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function read() {
      try {
        const current = await relationshipApi.job(
          research,
          run,
          controller.signal,
        );
        if (
          current.result_handle !== id ||
          current.content_result_id !== resultId
        )
          throw new Error("原结果绑定已改变。");
        if (controller.signal.aborted) return;
        setJob(current);
        if (current.ess_status === "running") timer = setTimeout(read, 750);
        if (current.ess_status === "available") {
          const updated = await relationshipApi.result(
            research,
            id,
            inputId,
            resultId,
            controller.signal,
          );
          if (!updated.value.ess || !("version" in updated.value.ess))
            throw new Error("已完成的近似 ESS 尚未读到，可重新读取。");
          if (!controller.signal.aborted) onRead(updated);
        }
      } catch (cause) {
        if (!controller.signal.aborted) setError((cause as Error).message);
      }
    }
    void read();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [research, run, id, inputId, resultId, refresh, saved, onRead]);

  const running = job?.ess_status === "running";
  async function change(stop: boolean) {
    if (!job) return;
    setPending(true);
    setError("");
    try {
      const command = {
        operation_id: operationId(),
        expected_generation: job.generation,
      };
      setJob(
        await (stop ? relationshipApi.stop : relationshipApi.startESS)(
          research,
          run,
          command,
        ),
      );
      setRefresh((value) => value + 1);
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setPending(false);
    }
  }

  return (
    <section className="result-diagnostics" aria-label="对比的条件局部 ESS">
      <h3>对比的条件局部 ESS</h3>
      <p>按需计算在指定独立参照下的局部信息量。结果沿用原拟合及对比。</p>
      {saved ? (
        <p>原结果已保存 ESS，可在主结果查看各对比的读数。</p>
      ) : (
        <button
          disabled={
            pending ||
            !job ||
            (!running &&
              (job.status === "queued" ||
                job.status === "running" ||
                job.ess_status === "available"))
          }
          onClick={() => void change(running)}
        >
          {running
            ? "停止近似 ESS"
            : job?.ess_status === "failed" || job?.ess_status === "stopped"
              ? "重新计算近似 ESS"
              : "计算近似 ESS"}
        </button>
      )}
      {running && <p role="status">正在计算近似 ESS…</p>}
      {job?.ess_error && <p role="status">{job.ess_error}</p>}
      {error && (
        <p role="alert">
          {error}{" "}
          <button
            onClick={() => {
              setError("");
              setRefresh((value) => value + 1);
            }}
          >
            重新读取
          </button>
        </p>
      )}
    </section>
  );
}
