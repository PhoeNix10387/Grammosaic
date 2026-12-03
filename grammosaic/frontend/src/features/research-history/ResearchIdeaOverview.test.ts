import { expect, it } from "vitest";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { ideaGroups, ResearchIdeaOverview } from "./ResearchIdeaOverview";
import type { Activity } from "./researchHistoryProjection";

function activity(id: string, parent_id?: string, links: [string, "contrast" | "progression"][] = []): Activity {
  return {id, title:id, question:id, parent_id, created_at:id, updated_at:id,
    relations:links.map(([target_id,kind]) => ({target_id,kind,record_id:id+target_id}))};
}

it("retains the actual contrast and synthesis without promoting intermediate work or unattached products", () => {
  const nodes = [activity("q"), activity("setup","q"), activity("a","q",[["setup","progression"]]),
    activity("b","q",[["a","contrast"]]), activity("joint","q",[["a","progression"],["b","progression"]]),
    activity("loose")];
  const [group] = ideaGroups(nodes,new Map(), "loose");
  expect(group.branches.map(a=>a.id)).toEqual(["a","b"]);
  expect(group.joins.map(a=>a.id)).toEqual(["joint"]);
});

it("preserves independent questions and the owner of a nested branch", () => {
  const nodes = [activity("q"),activity("part","q"),activity("a","part"),activity("b","part"),activity("q2")];
  const [first,second] = ideaGroups(nodes,new Map(),"loose");
  expect(first.parentOf.get("b")).toBe("part");
  expect(second.root.id).toBe("q2");
  expect(first.joins).toEqual([]);
});

it("keeps the owning question's finding when its branches open and never attributes it to a child", () => {
  const nodes = [activity("question"), activity("first", "question"), activity("second", "question")];
  const output = renderToStaticMarkup(createElement(ResearchIdeaOverview, {
    groups: ideaGroups(nodes, new Map(), "loose"),
    findings: {question: "Overall finding", first: "Branch finding"},
    arrivalIds: new Set<string>(), onZoom: () => {}, onReason: () => {},
  }));
  const nodesHtml = output.split(/data-idea="[^"]+"/).slice(1).map(node => node.split("</button>")[0]);
  expect(nodesHtml).toHaveLength(3);
  expect(nodesHtml[0]).toContain("Overall finding");
  expect(nodesHtml[1]).toContain("Branch finding");
  expect(nodesHtml[2]).not.toContain("finding");
});

it("preserves an intermediate activity carrying its own current finding", () => {
  const middle = activity("middle", "q");
  const end = activity("end", "middle", [["middle", "progression"]]);
  const [group] = ideaGroups([activity("q"), middle, end], new Map(), "loose", {middle: "Independently supported finding"});
  expect(group.branches.map(a => a.id)).toEqual(["middle", "end"]);
  expect(group.parentOf.get("end")).toBe("middle");
});
