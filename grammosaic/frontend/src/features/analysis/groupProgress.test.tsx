// @vitest-environment jsdom
import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { groupProgress, GroupProgressContext } from "./groupProgress";
import { AssistantPageLinks } from "../assistant/AssistantPageLinks";
import type { Task } from "../assistant/taskState";
import type { RelationshipJob, RelationshipPlan } from "../../shared/api/relationships";
import type { components } from "../../shared/api/generated";

it("counts the delegated members including failed preparation, and opens the exact readable result", () => {
  const task = {id: "overview", research_id: "r", preparation_members: [
    {preparation_job_id:"a", generation:1, status:"ready"},
    {preparation_job_id:"b", generation:1, status:"ready"},
    {preparation_job_id:"c", generation:1, status:"failed"},
    {preparation_job_id:"d", generation:1, status:"ready"},
  ]} as Task;
  const preps = ["a", "b", "d"].map(id => ({id, research_id:"r", preparation_id:id, status:"ready",
    generation:id === "d" ? 2 : 1})) as components["schemas"]["PreparationOut"][];
  const plans = ["a","b"].map(id => ({id, research_id:"r", revision:2,
    preparation:{preparation_id:id,preparation_job_id:id}})) as RelationshipPlan[];
  const run = {id:"latest",research_id:"r",plan_id:"a",revision:2,kind:"run",status:"succeeded",
    input_id:"input",result_handle:"result",content_result_id:"content",created_at:"2"} as RelationshipJob;
  const progress = groupProgress("r",[task],preps,plans,[
    run,{...run,id:"previous",created_at:"1"}, {...run,plan_id:"b",revision:1},
  ]);
  const status = progress.get("task:overview");
  expect(status?.results).toEqual([run]);
  expect(status).toBe(progress.get("job:latest"));
  const open = vi.fn();
  render(<GroupProgressContext.Provider value={progress}><AssistantPageLinks task={task} onOpenDelivery={open}/></GroupProgressContext.Provider>);
  expect(screen.getByText(/1 项已有结果，1 项可开始拟合，1 项未完成，1 项待核对/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button",{name:"查看已完成的结果"}));
  expect(open).toHaveBeenCalledWith({kind:"job",id:"latest",result_id:"result"});
});
