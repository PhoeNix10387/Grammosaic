# Grammosaic

These instructions cover [all four projects](README.md). Prioritize scientific validity and usability for language typologists. Keep engineering proportional to the research need.

## Decisions and collaboration

- Revisit existing designs and make routine engineering decisions independently. Discuss major scientific assumptions and changes to research design with the user before implementing them.
- Proactively use GPT-6.3 Astra subagents for parallel tasks or independent review when this improves speed or quality. Keep small, tightly coupled changes with one owner.
- Give each subagent a clear deliverable and non-overlapping write scope. The lead agent integrates the work, resolves disagreements and verifies the combined result.

## Development

- From the repository root, run `source grammosaic/scripts/dev/env.sh` before Python, Node or R. Use [isolated research stores](grammosaic/docs/operations/commands.md#隔离开发环境) for tests. Keep production data and services untouched unless authorized.
- Verify changed behavior and update relevant documentation. Write model instructions and `research-methods` references in English, other project documentation in Chinese.
- Keep credentials, private data and local experiment outputs out of Git. Edit this file only at the user's explicit request.
