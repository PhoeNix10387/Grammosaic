"""Build the visible menu and the result of opening it from one permitted surface."""

from grammosaic.assistant.tools.capability_routes import route_requests
from grammosaic.assistant.tools.registry import capability_navigation


def optional_routes(agent):
    if agent.ctx.worker_scope is not None:
        return set()
    controls = {"finish.report", "finish.activity"}
    if agent._can_set_direction() and agent.brief_delivery:
        controls.add("finish.direction")
    if not agent.requirements.background_delivery:
        controls.add("search_variables")
    return controls


def discovery_instructions(permitted, controls, *, upload=False):
    text = (
        "Open several groups from capabilities.domains together with tools(names=[...]). "
        "Use exact names for full contracts, discover:<purpose> for alternatives or "
        "discover:functions for the authorized index."
    )
    if "search_variables" in controls:
        text += " Use variable search to find new measurements."
    if upload and "code.execute" in permitted:
        text += (
            " For Python/R on the attached tables, request tools(names=['code execution']) "
            "with the file read. This group includes script execution and saving outputs."
        )
    elif "code.execute" in permitted:
        text += " Use code execution for scripts or code.execute for all inputs and assessment."
    if "workspace.inquiry.save" in permitted:
        text += " Inquiry links questions and findings. Activities organize work sessions."
    return text


def open_routes(agent, requested):
    """Resolve a whole request together. A direct name takes precedence over a group."""
    current = agent.requirements.allowed_tools
    before = set(agent.tools.tools if current is None else current)
    controls = optional_routes(agent)
    visible = agent.optional_controls()
    if not agent.brief_delivery:
        visible.update(controls - {"search_variables"})
    permitted = agent.permitted_routes()
    objects = agent.reference_kinds | agent.discussion_objects | agent._stage_objects
    unavailable = agent.tool_availability()
    groups = []
    routes = permitted | controls
    matched, selection = route_requests(
        requested, routes, objects, unavailable, selected=groups
    )
    selected_controls = controls.intersection(matched)
    names = [name for name in matched if name not in selected_controls]
    opened = agent.open_tools(
        names, discovery=True, explicit=requested, groups=groups,
        has_control=bool(selected_controls or selection),
    )
    agent._opened_controls.update(selected_controls)
    new = (set(opened["available_tools"] or ()) - before) | opened["expanded"]
    receipt = {"opened_tools": sorted(new | (selected_controls - visible))}
    if unavailable:
        all_matches, _ = route_requests(requested, routes, objects)
        skipped = {n: unavailable[n] for n in all_matches if n in unavailable and n not in matched}
        if skipped:
            receipt["currently_unavailable"] = skipped
    if selection:
        exposed = agent.requirements.allowed_tools
        receipt["catalogue"] = capability_navigation(
            {name: agent.model_tool(name) for name in agent.tools.tools if name in permitted},
            permitted, selection=selection,
            opened=permitted if exposed is None else set(exposed), objects=objects,
            unavailable=unavailable, controls=controls,
        )
        if outages := receipt["catalogue"].pop("currently_unavailable", None):
            receipt.setdefault("currently_unavailable", {}).update(outages)
    already = (opened["requested_tools"] & before - new) | (selected_controls & visible)
    if already:
        receipt["already_available"] = sorted(already)
    if opened.get("unavailable_tools"):
        receipt.update(
            unavailable_tools=opened["unavailable_tools"],
            diagnostic=opened["diagnostic"],
        )
    return receipt


class DiscoveryProgress:
    """Detect only consecutive identical no-op discovery turns, never repeated scientific reads."""

    def __init__(self):
        self.previous = None
        self.repeats = 0

    def reset(self):
        self.previous = None
        self.repeats = 0

    def observe(self, names, receipt, *, version, work):
        if receipt.get("opened_tools") or "kept_readings" in receipt:
            self.reset()
            return
        # Include what was actually returned, not just the request. Access changes,
        # current work and new directory answers can make the same request useful.
        state = (sorted(set(names)), dict(receipt), version, work)
        if state != self.previous:
            self.previous, self.repeats = state, 0
            return
        self.repeats += 1
        if self.repeats > 1:
            raise RuntimeError(
                "no_progress: repeated identical menu request after an unchanged directory. "
                "No research read or operation was blocked."
            )
        receipt["instruction"] = (
            "This request returned the same menu again. Opening a tool does not run it. "
            "Call the exposed function directly, choose a different group, or answer from "
            "the available evidence. Repeating just this request again will stop the loop."
        )
