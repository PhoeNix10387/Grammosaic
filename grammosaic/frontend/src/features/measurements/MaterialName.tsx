import { useEffect, useId, useState } from "react";
import { createPortal } from "react-dom";
import type { Material } from "../../shared/api/workspace";
import type { CardRef } from "../../shared/contracts";
import { materialCard, materialProduct, materialReference } from "../../shared/materials";
import { Modal } from "../../shared/Modal";
import type { Study } from "../../shared/study";
import { TransformProvenance } from "../analysis/TransformEditor";

/** All material lists inspect the exact reading represented by the row. */
export function MaterialName({
  material, name = material.name, study, cards, onRead, descriptionId,
}: {
  material: Material;
  name?: string;
  study: Study;
  cards: CardRef[];
  onRead: (material: Material) => void;
  descriptionId?: string;
}) {
  const card = materialCard(material, cards);
  const product = materialProduct(material, study.server);
  const [provenance, setProvenance] = useState(false);
  const [tooltip, setTooltip] = useState<{ left: number; top: number }>();
  const tooltipId = useId();
  const title = card?.name && card.name !== name ? `${name}（${card.name}）` : name;
  const action = !product ? "查看定义"
    : !card ? "查看加工依据"
    : product.method.kind === "code" ? "查看定义与加工依据" : "查看定义与加工前后";

  useEffect(() => {
    if (!tooltip) return;
    const clear = () => setTooltip(undefined);
    window.addEventListener("scroll", clear, true);
    return () => window.removeEventListener("scroll", clear, true);
  }, [tooltip]);

  return (
    <>
      <button
        type="button"
        className="material-name"
        title={`${action}　${title}`}
        aria-description={action}
        aria-describedby={[descriptionId, tooltip && tooltipId].filter(Boolean).join(" ") || undefined}
        onFocus={event => {
          if (title.length <= 28 && title === name) return;
          const rect = event.currentTarget.getBoundingClientRect();
          setTooltip({
            left: Math.max(8, Math.min(rect.left, window.innerWidth - 328)),
            top: Math.max(8, Math.min(rect.bottom + 4, window.innerHeight - 160)),
          });
        }}
        onBlur={() => setTooltip(undefined)}
        onKeyDown={event => {
          if (event.key === "Escape" && tooltip) {
            event.stopPropagation();
            setTooltip(undefined);
          }
        }}
        onClick={() => {
          setTooltip(undefined);
          if (product && !card) setProvenance(true);
          else onRead(material);
        }}
      >
        {name}
      </button>
      {tooltip && createPortal(
        <div id={tooltipId} role="tooltip" className="bag-tooltip" style={tooltip}>
          {title}
        </div>, document.body,
      )}
      {provenance && product && createPortal(
        <Modal
          title={`${name} · 加工依据`}
          discussionReference={materialReference(material, study.draft.question)}
          layout="reading"
          close={() => setProvenance(false)}
        >
          <TransformProvenance
            product={product}
            research={study.server.id}
            inputNames={product.input_materials.length
              ? product.input_materials.map(item => item.name)
              : product.input_variable_ids}
          />
        </Modal>, document.body,
      )}
    </>
  );
}
