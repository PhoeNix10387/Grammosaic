import { lazyReading } from "../../shared/LazyReading";
import { readingModule } from "../../shared/readingModule";

export const NativeCodeView = lazyReading("代码结果", (attempt) =>
  readingModule(
    "NativeCodeView",
    () => import("./NativeCodeView"),
    attempt,
  ).then((m) => m.NativeCodeView),
);

export const NativeChartPreview = lazyReading("代码结果", (attempt) =>
  readingModule(
    "NativeCodeView",
    () => import("./NativeCodeView"),
    attempt,
  ).then((m) => m.NativeChartPreview),
);
