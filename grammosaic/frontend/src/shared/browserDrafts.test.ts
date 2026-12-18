// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import { BrowserDrafts } from "./browserDrafts";
import { readComposer, writeComposer } from "../features/assistant/composerDraft";
import { stageFile } from "../app/researchStart";

afterEach(() => {
  vi.restoreAllMocks();
  localStorage.clear();
  sessionStorage.clear();
});

it("separates tabs, owners, formal answers, pending operations and the new question", () => {
  const one = new BrowserDrafts("a");
  one.write("question", "r", { text: "old" });
  one.write("delivery", "r", { operation: "issued" });
  one.write("choice", "r", { operation: "formal" });
  const first = new BrowserDrafts("a");
  const other = new BrowserDrafts("b");
  expect(first.read("question", "r")).toEqual({ text: "old" });
  expect(first.read("delivery", "r")).toEqual({ operation: "issued" });
  expect(first.read("choice", "r")).toEqual({ operation: "formal" });
  expect(first.read("question", "s")).toBeUndefined();
  expect(other.read("question", "r")).toBeUndefined();
  other.write("question", "r", { text: "different" });
  sessionStorage.clear();
  const two = new BrowserDrafts("a");
  expect(two.read("question", "r")).toBeUndefined();
  two.write("question", "r", { text: "another" });
  expect(one.read("question", "r")).toEqual({ text: "old" });
  expect(new BrowserDrafts("a").read("question", "r")).toEqual({ text: "another" });
  two.clear("r");
  expect(one.read("delivery", "r")).toBeUndefined();
  expect(one.read("question", "r")).toBeUndefined();
  expect(other.read("question", "r")).toEqual({ text: "different" });
});

it("remembers an explicit decision to exclude the canvas before the first word is typed", () => {
  const book = new BrowserDrafts("a");
  const empty = { prompt: "", web: false, references: [], labels: [], replies: {} };
  const reading = { parentTaskId: "selected", reading_cleared: true };
  writeComposer(book, "r", { ...empty, reading });
  expect(readComposer(new BrowserDrafts("a"), "r")?.reading).toEqual(reading);
  writeComposer(book, "r", empty);
  expect(readComposer(book, "r")).toBeUndefined();
  book.write("question", "r", { ...empty, labels: [null] });
  expect(readComposer(book, "r")).toBeUndefined();
});

it("never persists local bytes and retains the original web setting", () => {
  const book = new BrowserDrafts("a");
  book.write("interest", "", {
    files: [stageFile(new File(["private"], "sample.csv"))],
    web: false,
  });
  expect(JSON.stringify(localStorage)).not.toContain("private");
  expect(book.read<{ files: unknown[] }>("interest")?.files[0]).not.toHaveProperty("file");
  expect(book.read("interest")).toMatchObject({ web: false });
  book.enable(false);
  book.write("question", "id", { message: "unsaved" });
  expect(book.hasDrafts()).toBe(false);
  expect(new BrowserDrafts("a").status()).toBe("off");
  book.enable(true);
  book.write("question", "id", { message: "new" });
  book.logout();
  expect(new BrowserDrafts("a").hasDrafts()).toBe(false);
});
it("does not consume incomplete composer data or revive a stale value on a quota error", () => {
  const book = new BrowserDrafts("a");
  book.write("question", "r", { prompt: "uncertain" });
  expect(readComposer(book, "r")).toBeUndefined();
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
    throw new Error("quota");
  });
  book.write("question", "r", { prompt: "new" });
  expect(book.status()).toBe("unavailable");
  expect(book.hasDrafts()).toBe(false);
});
it("continues when access to browser storage is denied", () => {
  vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
    throw new Error("privacy");
  });
  const book = new BrowserDrafts("a");
  expect(book.status()).toBe("unavailable");
  book.write("interest", "", { question: "not saved" });
  expect(book.read("interest")).toBeUndefined();
});
