import { expect, it } from "vitest";
import { assistantMessageId, userDiscussionMessage } from "./discussionMessages";
import type { Event, Task } from "./taskState";

it("uses the original reply id even when its products or generation have changed", () => {
  const task = { generation: 3, products: [{ label: "地图" }] } as unknown as Task;
  const saved = { generation: 2, kind: "result", id: 12, data: { text: "答复" }, at: "" } as Event;
  expect(assistantMessageId(task, [saved])).toBeUndefined();
  expect(assistantMessageId({ ...task, assistant_message_event_id: 19 } as Task, [saved])).toBe(19);
  expect(assistantMessageId(task, [saved, { ...saved, id: 23, generation: 3 }])).toBe(23);
});

it("uses the saved user wording and identity from the matching generation", () => {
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
    text: "原始补充\n含换行", eventId: 5,
  });
});
