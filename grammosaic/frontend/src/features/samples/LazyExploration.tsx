import { lazyReading } from "../../shared/LazyReading";
import { readingModule } from "../../shared/readingModule";

export const SourceExploration = lazyReading("样本探索", (attempt) =>
  readingModule(
    "SourceExploration",
    () => import("./SourceExploration"),
    attempt,
  ).then((m) => m.SourceExploration),
);
