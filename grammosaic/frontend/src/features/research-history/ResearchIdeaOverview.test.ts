import { expect, it } from "vitest";
import { ideaGroups } from "./ResearchIdeaOverview";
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
