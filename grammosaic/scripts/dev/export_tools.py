"""Export tool/skill/artifact contracts without creating storage or loading models."""

import argparse
import json
from pathlib import Path

from grammosaic.assistant.skills.registry import SkillRegistry
from grammosaic.assistant.tools.contracts import ToolResult
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.tools.registry import capability_navigation, tool_catalogue
from grammosaic.assistant.variables.batch import Screening
from grammosaic.assistant.workflows.runner import Decision, Report, TaskRequirements
from grammosaic.config import ResourceConfig
from grammosaic.data.variables.catalog import FoundationCatalog
from grammosaic.research.workspace import ResearchService

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Output JSON path outside the documentation tree")
    args = parser.parse_args()
    config = ResourceConfig()
    tools = ResearchTools(
        ResearchService(None, FoundationCatalog(config.research_data_root)), config
    )
    skills = SkillRegistry()
    value = {
        "schema": "research-tools-v2",
        "tools": tools.descriptors(),
        "navigation": capability_navigation(tools.tools, set(tools.tools)),
        "discovery": tool_catalogue(tools.tools, set(tools.tools)),
        "skills": skills.catalogue(),
        "artifacts": {
            model.__name__: model.model_json_schema()
            for model in (
                ToolResult,
                Decision,
                Report,
                TaskRequirements,
                Screening,
            )
        },
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
