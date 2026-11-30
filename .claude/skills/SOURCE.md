# Third-party skills

The skill folders in this directory are copied from two upstream repositories (MIT License each):

| Source | Commit | Folders copied | License file |
|---|---|---|---|
| https://github.com/mattpocock/skills | adadb05629fd2a12717e1db6b4aa698116b6c3c9 | `skills/engineering/*`, `skills/productivity/*` (27 skills) | `LICENSE-mattpocock-skills` |
| https://github.com/obra/superpowers | 22f0b463e7a5e579904dd6211a520321035526f7 | `skills/*` (15 skills) | `LICENSE-obra-superpowers` |

The superpowers plugin's SessionStart hook (which injects `using-superpowers` into every session) is not installed.

## Local changes

Duplicates removed to keep one skill per job: `code-review` (mattpocock; it shadowed Claude Code's built-in
`/code-review`, which `implement` and `implement-spec` now call), `test-driven-development` and
`systematic-debugging` (superpowers). References to the removed superpowers skills were repointed to
`tdd` and `diagnosing-bugs`. Kept: `requesting-code-review` (other superpowers skills use its files).

To update: re-copy those folders from the upstream repositories.
