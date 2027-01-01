import {
  createContext,
  useContext,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
  type RefObject,
} from "react";
import { createPortal } from "react-dom";
import type { ResearchObjectReference } from "./api/workspace";

export type ModalDiscussionReference =
  | ResearchObjectReference
  | null
  | "inherit";

type ReadingPanel = { page: string; stage: RefObject<HTMLElement | null> };
type ModalSlot = {
  element: HTMLElement;
  home: boolean;
  reference?: ModalDiscussionReference;
  reveal?: () => void;
  panel?: ReadingPanel;
};

type Dock = {
  attach: (
    slot: HTMLElement,
    home?: boolean,
    reveal?: () => void,
    panel?: ReadingPanel,
  ) => () => void;
  reveal: () => void;
  collapsedOnOpen: () => boolean;
  preserveReading: () => () => void;
  setReference: (
    slot: HTMLElement,
    reference: ModalDiscussionReference,
  ) => void;
};

type Reading = {
  element: HTMLElement;
  top: number;
  anchor?: HTMLElement;
  offset: number;
};
function captureReading(host: HTMLElement): Reading[] {
  return Array.from(
    host.querySelectorAll<HTMLElement>(".assistant-output"),
  ).map((element) => {
    const bounds = element.getBoundingClientRect();
    const anchor = Array.from(
      element.querySelectorAll<HTMLElement>(
        "p,li,h2,h3,h4,pre,blockquote,.user-question",
      ),
    ).find((child) => child.getBoundingClientRect().bottom > bounds.top);
    return {
      element,
      top: element.scrollTop,
      anchor,
      offset: anchor ? anchor.getBoundingClientRect().top - bounds.top : 0,
    };
  });
}
function restoreReading(reading: Reading[]) {
  for (const { element, top, anchor, offset } of reading) {
    // An explicit task change replaces its text and owns the new scroll position.
    if (element.closest("[hidden]") || (anchor && !element.contains(anchor)))
      continue;
    element.scrollTop = top;
    if (anchor?.isConnected && element.getClientRects().length) {
      element.scrollTop +=
        anchor.getBoundingClientRect().top -
        element.getBoundingClientRect().top -
        offset;
    }
  }
}
export const ModalAssistantContext = createContext<Dock | null>(null);
export const RecallAssistantContext = createContext<(() => void) | undefined>(undefined);
export const ModalReplyContext = createContext<(() => void) | undefined>(undefined);
export const AssistantModalContext = createContext<Pick<ModalSlot, "panel"> | null>(null);
export const ModalDiscussionContext =
  createContext<ResearchObjectReference | null>(null);

export function ModalAssistantProvider({
  assistant,
  workStatus,
  workStatusHome,
  homeCollapsed = false,
  discussionRequest,
  attachmentRequest,
  windowSlot,
  onRecall,
  onReply,
  children,
}: {
  assistant: ReactNode;
  workStatus?: ReactNode;
  workStatusHome?: RefObject<HTMLElement | null>;
  homeCollapsed?: boolean;
  discussionRequest?: { id: string; questionId?: string };
  attachmentRequest?: object;
  windowSlot?: HTMLElement;
  onRecall?: () => void;
  onReply?: () => void;
  children: ReactNode;
}) {
  const homeHidden = useRef(homeCollapsed);
  homeHidden.current = homeCollapsed;
  const [modal, setModal] = useState<ModalSlot | null>(null);
  const [discussionReference, setDiscussionReference] =
    useState<ResearchObjectReference | null>(null);
  const [host] = useState(() => {
    const element = document.createElement("div");
    element.className = "assistant-dock-content";
    return element;
  });
  const [workHost] = useState(() => {
    const element = document.createElement("div");
    element.className = "research-work-dock-content";
    return element;
  });
  const dock = useMemo<Dock & { watch: () => () => void; moveTo: (slot?: HTMLElement) => void }>(() => {
    const slots: ModalSlot[] = [];
    let mounted = false;
    let separate: HTMLElement | undefined;
    const placeWork = () => {
      if (!mounted) return;
      const dialog = slots.at(-1)?.element.closest("dialog");
      const destination = dialog?.querySelector<HTMLElement>(":scope > .modal-main > .modal-heading > .study-work-status")
        ?? dialog ?? workStatusHome?.current ?? document.body;
      if (workHost.parentElement === destination) return;
      const focused = document.activeElement;
      destination.appendChild(workHost);
      if (focused instanceof HTMLElement && workHost.contains(focused))
        focused.focus({ preventScroll: true });
    };
    const publishReference = () => {
      let reference: ResearchObjectReference | null = null;
      for (const slot of slots) {
        if (slot.reference !== "inherit") reference = slot.reference ?? null;
      }
      setDiscussionReference(reference);
    };
    let reading: Reading[] = [];
    const visible = () =>
      host.isConnected &&
      !host.closest("[hidden]") &&
      host.getClientRects().length > 0;
    const remember = (event?: Event) => {
      if (event && !(event.target as Element | null)?.matches?.(".assistant-output")) return;
      if (visible()) reading = captureReading(host);
    };
    const preserveReading = () => {
      remember();
      const saved = reading;
      return () => restoreReading(saved);
    };
    const place = () => {
      const restore = preserveReading();
      const destination = slots.at(-1);
      setModal(!separate && destination && !destination.home ? destination : null);
      publishReference();
      const container = separate ?? destination?.element;
      if (!container) host.remove();
      else if (host.parentElement !== container) container.appendChild(host);
      placeWork();
      restore();
    };
    return {
      moveTo(slot) {
        if (separate === slot) return;
        separate = slot;
        if (!slot) slots.at(-1)?.reveal?.();
        place();
        const owner = host.ownerDocument;
        owner.defaultView?.requestAnimationFrame?.(() => {
          if (separate !== slot || !visible() || host.ownerDocument !== owner) return;
          // Closing the other window must not take focus away from a main-page edit.
          if (!slot && owner.activeElement?.matches("input, textarea, [contenteditable=true]")) return;
          host.querySelector<HTMLTextAreaElement>("textarea:not(:disabled)")?.focus({ preventScroll: true });
        });
      },
      collapsedOnOpen() {
        const parent = slots.at(-1);
        return parent && !parent.home ? parent.element.hidden : homeHidden.current;
      },
      reveal() {
        if (!separate) slots.at(-1)?.reveal?.();
      },
      watch() {
        mounted = true;
        placeWork();
        host.addEventListener("scroll", remember, true);
        return () => {
          mounted = false;
          host.removeEventListener("scroll", remember, true);
          workHost.remove();
          if (separate) host.remove();
        };
      },
      preserveReading,
      setReference(slot, reference) {
        const entry = slots.find((item) => item.element === slot);
        if (entry) entry.reference = reference;
        publishReference();
      },
      attach(slot, home = false, reveal, panel) {
        const entry = { element: slot, home, reveal, panel };
        if (home) slots.unshift(entry);
        else slots.push(entry);
        place();
        return () => {
          slots.splice(slots.indexOf(entry), 1);
          place();
        };
      },
    };
  }, [host, workHost, workStatusHome]);
  useLayoutEffect(() => dock.watch(), [dock]);
  useLayoutEffect(() => dock.moveTo(windowSlot), [dock, windowSlot]);
  useLayoutEffect(() => {
    if (discussionRequest || attachmentRequest) dock.reveal();
  }, [dock, discussionRequest, attachmentRequest]);
  // Keep one portal target: moving between dialogs must not remount the assistant.
  return (
    <ModalAssistantContext.Provider value={dock}>
      <RecallAssistantContext.Provider value={windowSlot ? onRecall : undefined}>
        <ModalReplyContext.Provider value={windowSlot ? undefined : onReply}>
          {children}
        </ModalReplyContext.Provider>
        {workStatus && createPortal(workStatus, workHost)}
        {createPortal(
          <AssistantModalContext.Provider value={modal}>
            <ModalDiscussionContext.Provider value={discussionReference}>
              {assistant}
            </ModalDiscussionContext.Provider>
          </AssistantModalContext.Provider>,
          host,
        )}
      </RecallAssistantContext.Provider>
    </ModalAssistantContext.Provider>
  );
}

export function AssistantHome({
  reference = null,
}: {
  reference?: ResearchObjectReference | null;
}) {
  const dock = useContext(ModalAssistantContext);
  const ref = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => dock?.attach(ref.current!, true), [dock]);
  useLayoutEffect(() => {
    dock?.setReference(ref.current!, reference);
  }, [dock, reference]);
  return <div className="assistant-dock-home" ref={ref} />;
}
