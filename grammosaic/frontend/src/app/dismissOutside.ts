/** The workbench menus must also close when panel interactions stop propagation. */
export function dismissOutside(host: HTMLElement, dismiss: () => void) {
  const outside = (event: Event) => {
    if (!host.contains(event.target as Node)) dismiss();
  };
  const doc = host.ownerDocument;
  doc.addEventListener("pointerdown", outside, true);
  doc.addEventListener("focusin", outside, true);
  return () => {
    doc.removeEventListener("pointerdown", outside, true);
    doc.removeEventListener("focusin", outside, true);
  };
}
