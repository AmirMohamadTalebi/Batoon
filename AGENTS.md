# Batoon update workflow

For each user-visible project update, bump `project.version` in `pyproject.toml` and update `docs/releases.md` in the same change.

- Use four numeric components (`A.B.C.D`) for new routine repository versions, starting at `0.1.25.2`. Bump the fourth component for small fixes and documentation, with focused checks for the affected areas. Bump the third component for features or compatible API additions, with the full test suite. Reserve the first and second components for larger milestones; these also require the full suite. Call out API changes that require users to change their code.
- Run the full checks for the numbering transition itself. Preserve all historical three-component versions in the release log. Changes solely to these internal instructions do not require a version bump.
- Set the current repository version on the releases page and add a dated entry describing the user-visible changes. Keep previous entries.
- Record repository updates separately from public publishing. Only announce a public release or package upload after it has happened.
- After completing work, recommend one concrete next project update. Explain what it would enable and give a practical use case or a short proposed syntax example. Present the recommendation for review when implementation has not been authorized.
- Prioritize developing Batoon's library API. Use example bots to explain or verify library features. Propose new bots only when the user explicitly asks for one.
