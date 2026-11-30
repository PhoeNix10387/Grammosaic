import { expect, it } from "vitest";
import { assistantDiscussionReferences, userDiscussionMessage } from "./discussionMessages";
import type { Event, Task } from "./taskState";

it("attaches the delivered map selection with its exact objects and reading", () => {
  const reading = {
    kind: "visualization",
    visualization_id: "map",
    reading: "map",
    object_keys: ["language:a", "language:b"],
  };
  const task = {
    references: [],
    products: [{
      label: "地图选区",
      target: { kind: "visualization", id: "map", visualization_reading: reading },
    }],
  } as unknown as Task;
  expect(assistantDiscussionReferences(task)).toEqual([reading]);
});

it("uses the saved user wording and references from the matching generation", () => {
  const chart = {
    kind: "code",
    run_id: "original",
    artifact_name: "figure.view.json",
    selection_ids: ["selected"],
  };
  const task = { generation: 2, references: [] } as unknown as Task;
  const events: Event[] = [
    {
      id: 1, generation: 1, kind: "message", at: "",
      data: { role: "user", source: "user_request", text: "第一条消息", references: [] },
    },
    {
      id: 5, generation: 2, kind: "message", at: "",
      data: { role: "user", source: "user_request", text: "原始补充\n含换行", references: [{ request: chart }] },
    },
    {
      id: 6, generation: 2, kind: "message", at: "",
      data: { role: "user", source: "host_continuation", text: "任务恢复", references: [] },
    },
  ];
  expect(userDiscussionMessage(task, events, "拼接后的任务问题")).toEqual({
    text: "原始补充\n含换行", references: [chart], eventId: 5, generation: 2,
  });
});
