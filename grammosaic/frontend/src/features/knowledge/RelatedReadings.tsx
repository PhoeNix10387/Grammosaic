import { useEffect, useState } from "react";
import { useObjectRead } from "../../shared/useObjectRead";
import { request } from "../../shared/api/client";
import { Modal } from "../../shared/Modal";
import { ModalAssistantContext } from "../../shared/ModalAssistant";
import { EvidenceReader, type Location } from "../evidence/EvidenceReader";
import { base, type S, useEditionChanges } from "./editions";
import { Readings } from "./Readings";

/** Keep catalog results independent. Only an explicit query may surface private matches. */
export function RelatedReadings({
  research,
  query,
}: {
  research: string;
  query: string;
}) {
  const [settled, settle] = useState("");
  const [open, show] = useState(false);
  const [target, select] = useState<Location>();
  const refresh = useEditionChanges();
  useEffect(() => {
    const t = setTimeout(() => settle(query), 250);
    return () => clearTimeout(t);
  }, [query]);
  const eligible = query.length > 0 && query === settled;
  const body = JSON.stringify({ collection: "personal", query, limit: 1 });
  const page = useObjectRead(
    eligible ? research + body : null,
    (signal) =>
      request<S["ReadingPage"]>(base(research) + "/find", {
        method: "POST",
        body,
        signal,
        readOnly: true,
      }),
    String(refresh),
  );
  if (!open && !page.value?.total) return null;
  return (
    <>
      {page.value?.total ? (
        <button
          type="button"
          className="text-button related-readings"
          onClick={() => show(true)}
        >
          个人笔记 {page.value.total}
        </button>
      ) : null}
      {open && (
        <ModalAssistantContext.Provider value={null}>
          <Modal
            title="相关笔记"
            close={() => show(false)}
            className="evidence-reader"
            layout="reading"
          >
            <article className="evidence-sheet">
              <Readings
                research={research}
                initialSearch={{ query, collection: "personal" }}
                select={select}
              />
            </article>
          </Modal>
          {target && (
            <EvidenceReader
              research={research}
              target={target}
              close={() => select(undefined)}
            />
          )}
        </ModalAssistantContext.Provider>
      )}
    </>
  );
}
