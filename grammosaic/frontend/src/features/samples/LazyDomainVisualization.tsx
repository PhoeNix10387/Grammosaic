import { lazyReading } from "../../shared/LazyReading";
import { readingModule } from "../../shared/readingModule";

export const DomainVisualizationReading = lazyReading("可视化", (attempt) =>
  readingModule(
    "DomainVisualization",
    () => import("./DomainVisualization"),
    attempt,
  ).then((m) => m.DomainVisualizationReading),
);
