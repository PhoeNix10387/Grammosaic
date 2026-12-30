import { createContext } from "react";
import type { ResearchFile } from "../../shared/api/files";
import type { InquiryOverview, Measurement, PathTarget } from "../../shared/api/workspace";
import type { Task } from "./taskState";
import type { CitedRow } from "../evidence/SourceReadings";

export type UploadReading = { reading: ResearchFile; row?: number; expected?: CitedRow };

/** Both the conversation and the record open originals in the owning workspace. */
export const ReplyReading = createContext<
  | {
      research: string;
      files?: ResearchFile[];
      inquiry?: InquiryOverview | null;
      tasks: Task[];
      openTable: (value: UploadReading) => void;
      openMessage?: (id: string) => void;
      openTarget: (target: PathTarget) => void;
      currentVariable?: (measurement: Measurement) => (() => void) | undefined;
    }
  | undefined
>(undefined);
