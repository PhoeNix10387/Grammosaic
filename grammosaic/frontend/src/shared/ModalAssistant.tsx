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

type Dock = {
  attach: (
    slot: HTMLElement,
    home?: boolean,
    reveal?: () => void,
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
export const AssistantInModalContext = createContext(false);
export const ModalDiscussionContext =
  createContext<ResearchObjectReference | null>(null);

export function ModalAssistantProvider({
  assistant,
  workStatus,
  workStatusHome,
  homeCollapsed = false,
  discussionRequest,
  attachmentRequest,
  children,
}: {
  assistant: ReactNode;
  workStatus?: ReactNode;
  workStatusHome?: RefObject<HTMLElement | null>;
  homeCollapsed?: boolean;
  discussionRequest?: { id: string; questionId?: string };
  attachmentRequest?: object;
  children: ReactNode;
}) {
  const homeHidden = useRef(homeCollapsed);
  homeHidden.current = homeCollapsed;
  const [inModal, setInModal] = useState(false);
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
  const dock = useMemo<Dock & { watch: () => () => void }>(() => {
    const slots: {
      element: HTMLElement;
      home: boolean;
      reference?: ModalDiscussionReference;
      reveal?: () => void;
    }[] = [];
    let mounted = false;
    const placeWork = () => {
      if (!mounted) return;
      const dialog = slots.at(-1)?.element.closest("dialog");
      const destination = dialog ?? workStatusHome?.current ?? document.body;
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
      if (
        event &&
        !(
          event.target instanceof HTMLElement &&
          event.target.matches(".assistant-output")
        )
      )
        return;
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
      setInModal(!!destination && !destination.home);
      publishReference();
      if (destination) destination.element.appendChild(host);
      else host.remove();
      placeWork();
      restore();
    };
    return {
      collapsedOnOpen() {
        const parent = slots.at(-1);
        return parent && !parent.home ? parent.element.hidden : homeHidden.current;
      },
      reveal() {
        slots.at(-1)?.reveal?.();
      },
      watch() {
        mounted = true;
        placeWork();
        host.addEventListener("scroll", remember, true);
        return () => {
          mounted = false;
          host.removeEventListener("scroll", remember, true);
          workHost.remove();
        };
      },
      preserveReading,
      setReference(slot, reference) {
        const entry = slots.find((item) => item.element === slot);
        if (entry) entry.reference = reference;
        publishReference();
      },
      attach(slot, home = false, reveal) {
        const entry = { element: slot, home, reveal };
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
  useLayoutEffect(() => {
    if (discussionRequest || attachmentRequest) dock.reveal();
  }, [dock, discussionRequest, attachmentRequest]);
  // Keep one portal target: moving between dialogs must not remount the assistant.
  return (
    <ModalAssistantContext.Provider value={dock}>
      {children}
      {workStatus && createPortal(workStatus, workHost)}
      {createPortal(
        <AssistantInModalContext.Provider value={inModal}>
          <ModalDiscussionContext.Provider value={discussionReference}>
            {assistant}
          </ModalDiscussionContext.Provider>
        </AssistantInModalContext.Provider>,
        host,
      )}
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
