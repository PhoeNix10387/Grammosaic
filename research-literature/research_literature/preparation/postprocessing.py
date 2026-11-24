"""Refine persisted MinerU structures through the configured Responses client."""

from __future__ import annotations

import hashlib
import json
import shutil
from importlib.metadata import version
from pathlib import Path


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ResponsesRefinementClient:
    """MinerU's validated-JSON protocol, using the project's native Responses JSON Schema."""

    def __init__(self, provider, *, request_timeout=300):
        self.provider = provider
        self.request_timeout = request_timeout
        self.records = []

    async def request_validated_json(self, *, operation, prompt, validator, temperature):
        try:
            return await self._request_once(
                operation=operation, prompt=prompt, validator=validator, temperature=temperature
            )
        except ValueError as error:
            if self.records:
                self.records[-1]["validation_error"] = str(error)
            raise

    async def _request_once(self, *, operation, prompt, validator, temperature, feedback=None):
        if operation == "heading_review":
            rows = (
                json.loads(prompt.rsplit("Candidates:\n", 1)[1])
                if "Candidates:\n" in prompt
                else None
            )
            if rows is None:
                raise ValueError("Heading review requires exact candidate identities")
            decision_schema = {
                "type": "object",
                "properties": {
                    "status": {
                        "type": "string",
                        "enum": ["heading", "document_title", "non_heading", "uncertain"],
                    },
                    "level": {"enum": [None, 1, 2, 3, 4, 5, 6]},
                    "reason": {"type": "string"},
                },
                "required": ["status", "level", "reason"],
                "additionalProperties": False,
            }
            result_schema = {
                "type": "object",
                "properties": {r["id"]: decision_schema for r in rows},
                "required": [r["id"] for r in rows],
                "additionalProperties": False,
            }
        elif operation == "title_leveling":
            if "输入标题（JSON）：\n" not in prompt:
                raise ValueError("Title leveling requires exact title identities")
            titles = json.loads(prompt.split("输入标题（JSON）：\n", 1)[1].split("\n\n", 1)[0])
            result_schema = {
                "type": "object",
                "properties": {key: {"type": "integer", "enum": [2, 3, 4, 5, 6]} for key in titles},
                "required": list(titles),
                "additionalProperties": False,
            }
            prompt = (
                prompt.split("输出要求：", 1)[0]
                + "\nTitles:\n"
                + json.dumps(titles, ensure_ascii=False)
            )
        elif operation == "cross_page_table_cell_merge":
            result_schema = {"type": "array", "items": {"type": "integer", "enum": [0, 1]}}
            if "上一页表格最后一个数据行：\n" in prompt:
                previous = json.loads(
                    prompt.split("上一页表格最后一个数据行：\n", 1)[1].split("\n\n", 1)[0]
                )
                current = json.loads(
                    prompt.split("当前页表格第一个数据行：\n", 1)[1].split("\n\n", 1)[0]
                )
                if len(previous) != len(current):
                    raise ValueError("Unequal table-boundary column counts")
                result_schema.update(minItems=len(previous), maxItems=len(previous))
                prompt = (
                    prompt.split("输出示例：", 1)[0]
                    + f"Return exactly {len(previous)} flags, one per column."
                )

        else:
            raise ValueError("Unsupported refinement operation")
        schema = {
            "type": "object",
            "properties": {"result": result_schema},
            "required": ["result"],
            "additionalProperties": False,
        }
        raw, metrics = await self.provider.structured(
            owner_id="literature-postprocessing",
            name=operation,
            messages=[{"role": "user", "content": prompt}],
            schema=schema,
            thinking="disabled",
            timeout=self.request_timeout,
        )
        record = {
            "operation": operation,
            "contract_version": "native-schema-2",
            "validation_feedback": feedback,
            "prompt": prompt,
            "schema": schema,
            "response": raw,
            "metrics": metrics,
            "temperature_note": "MinerU temperature hint is not forwarded by Responses client",
        }
        self.records.append(record)
        data = json.loads(raw)
        if not isinstance(data, dict) or set(data) != {"result"}:
            raise ValueError("Invalid refinement response envelope")
        value = data["result"]
        if operation == "title_leveling" and (
            not isinstance(value, dict)
            or any(type(v) is not int or not 2 <= v <= 6 for v in value.values())
        ):
            raise ValueError("Invalid title levels")
        result = validator(value)
        if result is None:
            raise ValueError("Refinement response failed MinerU validation")
        record["validated"] = True
        return result


def content_without_refinements(value):
    if isinstance(value, dict):
        return {
            k: content_without_refinements(v)
            for k, v in value.items()
            if k not in {"level", "cell_merge"}
        }
    if isinstance(value, list):
        return [content_without_refinements(v) for v in value]
    return value


async def refine_saved(source: Path, output: Path, provider, *, heading_mode="batched"):
    if heading_mode not in {"batched", "whole-document"}:
        raise ValueError("Unknown heading review mode")
    """No PDF/model loading. Publish a new immutable result only after validation."""
    from mineru.backend.postprocess.llm_aided import aio_apply_llm_aided_postprocess
    from mineru.config import LLMAidedConfig, LLMAidedFeaturesConfig
    from mineru.parser import ParseResult
    from mineru.types import ParagraphTitleBlock

    if version("mineru") != "4.0.7":
        raise ValueError("This adapter is verified against MinerU 4.0.7")
    source = source.resolve()
    output = output.absolute()
    staging = output.with_name(output.name + ".partial")
    if output.exists() or staging.exists():
        raise FileExistsError("Use a new output identity")
    if source == output or source in output.parents:
        raise ValueError("Refined output must be separate from the source")
    before_hashes = {
        str(p.relative_to(source)): digest(p) for p in source.rglob("*") if p.is_file()
    }
    if (source / "input.json").exists():
        source_identity = json.loads((source / "input.json").read_text())
    elif (source / "refinement.json").exists():
        source_identity = json.loads((source / "refinement.json").read_text())["source_identity"]
    else:
        raise ValueError("Saved result lacks input identity or refinement provenance")
    before = json.loads((source / "document.json").read_text())
    parsed = ParseResult.from_dict(before)
    if not parsed.middle_json.is_full_document:
        raise ValueError("Whole-document input is required for this refinement")
    staging.mkdir(parents=True)
    adapter = ResponsesRefinementClient(
        provider, request_timeout=900 if heading_mode == "whole-document" else 300
    )
    # The injected adapter owns real credentials; MinerU's native chat client is never created.
    config = LLMAidedConfig(
        api_key="injected-client",
        base_url="https://unused.invalid/v1",
        model=provider.model,
        features=LLMAidedFeaturesConfig(title_leveling=False, cross_page_table_cell_merge=True),
    )
    try:
        from research_literature.preparation.heading_review import (
            PROMPT_VERSION,
            build_prompt,
            candidates,
            review_batches,
            validate,
        )

        rows = candidates(before)
        decisions = {}
        outline = [{"id": r["id"], "page": r["page"], "text": r["text"][:160]} for r in rows]
        batches = (
            ([rows] if rows else [])
            if heading_mode == "whole-document"
            else list(review_batches(rows))
        )
        for batch in batches:
            prompt = build_prompt(
                batch,
                before,
                outline=outline if len(batches) > 1 else None,
                preceding=list(decisions.items())[-12:],
            )
            decisions.update(
                await adapter.request_validated_json(
                    operation="heading_review",
                    prompt=prompt,
                    validator=lambda value, batch=batch: validate(value, batch),
                    temperature=0.1,
                )
            )
        for page in parsed.middle_json.pages:
            for block in page.blocks:
                decision = decisions.get(f"{page.page_idx}:{block.index}")
                if (
                    decision
                    and decision["status"] == "heading"
                    and isinstance(block, ParagraphTitleBlock)
                ):
                    block.level = decision["level"]
        (staging / "heading-review.json").write_text(
            json.dumps(
                {
                    "prompt_version": PROMPT_VERSION,
                    "heading_mode": heading_mode,
                    "candidates": rows,
                    "decisions": decisions,
                    "application": (
                        "Confirmed section levels applied; document-title, non-heading "
                        "and uncertain decisions are annotations. Original block types retained."
                    ),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        outline_lines = [
            "# Reviewed heading outline",
            "",
            "Levels below are review annotations; native block types remain preserved.",
            "",
        ]
        for candidate in rows:
            decision = decisions[candidate["id"]]
            if decision["status"] in {"heading", "document_title"}:
                outline_lines.append(
                    "#" * decision["level"]
                    + " "
                    + candidate["text"].replace("\n", " ")
                    + f" [PDF p.{candidate['page']}; {candidate['id']}]"
                )
        (staging / "reviewed-outline.md").write_text("\n".join(outline_lines) + "\n")
        await aio_apply_llm_aided_postprocess(parsed.middle_json, config, client=adapter)
        after = parsed.to_dict()
        if content_without_refinements(before) != content_without_refinements(after):
            raise ValueError("Unexpected text or layout modification")
        changes = []
        for old_page, new_page in zip(before["pages"], after["pages"], strict=True):
            for old, new in zip(
                old_page.get("blocks", []), new_page.get("blocks", []), strict=True
            ):
                for field in ["level", "cell_merge"]:
                    if old.get(field) != new.get(field):
                        changes.append(
                            {
                                "page": old_page["page_idx"] + 1,
                                "block": old["index"],
                                "field": field,
                                "before": old.get(field),
                                "after": new.get(field),
                            }
                        )
        if (source / "images").exists():
            shutil.copytree(source / "images", staging / "images")
        (staging / "document.json").write_text(parsed.to_json())
        (staging / "document.md").write_text(parsed.markdown())
        (staging / "structured_content.json").write_text(
            json.dumps(parsed.structured_content(), ensure_ascii=False, indent=2)
        )
        if any(digest(source / p) != h for p, h in before_hashes.items()):
            raise ValueError("Source changed during refinement")
        report = {
            "source": str(source),
            "source_files_sha256": before_hashes,
            "source_identity": source_identity,
            "parser": "MinerU 4.0.7",
            "model": provider.model,
            "api": "native Responses JSON Schema",
            "requests": adapter.records,
            "postprocessing_outcome": "reviewed" if adapter.records else "no_applicable_candidates",
            "prompt_version": PROMPT_VERSION,
            "heading_mode": heading_mode,
            "changes": changes,
            "source_unchanged": True,
            "pdf_reparsed": False,
            "text_layout_unchanged": True,
            "output_files_sha256": {
                str(p.relative_to(staging)): digest(p) for p in staging.rglob("*") if p.is_file()
            },
        }
        (staging / "refinement.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
        # Prove the saved postprocessed format can be read back, too.
        assert ParseResult.from_json((staging / "document.json").read_text()).to_dict() == after
        staging.rename(output)
        return report
    except BaseException as error:
        (staging / "failed.json").write_text(
            json.dumps(
                {
                    "error_type": type(error).__name__,
                    "requests": adapter.records,
                    "state": "failed; not an accepted representation",
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        raise
