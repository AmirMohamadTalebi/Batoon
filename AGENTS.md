# Batoon update workflow

For each user-visible project update, bump `project.version` in `pyproject.toml` and update `docs/releases.md` in the same change.

- Use a patch bump (third number) for fixes, documentation, and small compatible additions. Use a minor bump (second number) for substantial features or API changes, such as adding message and keyboard editing. Call out API changes that require users to change their code.
- Reserve the first number for an intentional major release. Changes solely to these internal instructions do not require a version bump.
- Set the current repository version on the releases page and add a dated entry describing the user-visible changes. Keep previous entries.
- Record repository updates separately from public publishing. Only announce a public release or package upload after it has happened.
- After completing work, recommend one concrete next project update. Explain what it would enable and give a practical use case or a short proposed syntax example. Present the recommendation for review when implementation has not been authorized.
- Prioritize developing Batoon's library API. Use example bots to explain or verify library features. Propose new bots only when the user explicitly asks for one.
