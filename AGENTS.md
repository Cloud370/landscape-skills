# AGENTS.md

This is the development repository for the landscape-router skill.

## Development Constraints

- Keep `skills/landscape-router/` independently installable. Use the instance OpenAPI, release artifacts, project documentation, and matching source revisions to verify Landscape behavior.
- Keep the Python and Node.js CLI behavior aligned and run the offline suite before opening a PR. See the [maintenance guide](README.md#维护和验收).
- Teach relationships and evidence that agents can apply across scenarios. Keep evaluation prompts and mock state in `tests/`. See [Agent benchmark maintenance](tests/agent-e2e.md).

## Commit Message

- Commit messages must be written in English.
