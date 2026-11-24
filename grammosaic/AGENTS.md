# Grammosaic

A research system for language typologists, built around a shared workbench for experts and Agents.
Prioritize scientific usefulness and research contributions; keep engineering proportional to the project's needs.

## Development rules

- Modify AGENTS.md only when explicitly requested by the user.
- Work across the whole project. Existing code, architecture and past decisions are revisable.
- Verify changed behavior and update relevant documentation.
- Write model-facing instructions in English and project documentation in Chinese.
- GPT-6.2 Sol subagents are authorized. Assign non-overlapping write scopes.
- Source `scripts/dev/env.sh` before Python/Node/R. Use isolated research stores for development tests.
- Keep credentials and generated development outputs out of Git.
