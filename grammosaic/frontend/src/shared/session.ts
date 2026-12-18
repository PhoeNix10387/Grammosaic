import { createContext } from "react";

/** Keep the workbench mounted for unsaved edits, but suspend its background readers. */
export const SessionPaused = createContext(false);
