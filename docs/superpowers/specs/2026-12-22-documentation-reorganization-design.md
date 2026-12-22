# README and script reference design

## Intent

Make the project easy for an administrator to understand and run manually or
through cron, while keeping a complete reference for its current commands.
This is a documentation change on the existing main branch.

## Approaches

1. **Short README and one script reference (selected by the user).** The README
   introduces the project and links to detailed command documentation. This keeps
   the entry point short without spreading the reference across many files.
2. **One reorganized README.** Everything stays searchable in one file, but the
   entry point remains long as the command options and workflows grow.

## File responsibilities

- `README.md`: project purpose, Python requirements, script overview with links,
  shared credentials setup, a short export-to-provisioning workflow, and links
  to operational guidance and test instructions. Aim for about 150 lines.
- `docs/script-reference.md`: shared exporter authentication and URL options;
  a consistent section for each of the eight executable scripts covering purpose,
  inputs and required headers, outputs, parameters and defaults, examples, and
  relevant validation or failure behavior. Include manual/cron guidance, exit
  codes, test instructions, and the responsibilities of the two helper modules.

## Coverage and constraints

Document actual CLI spelling and behavior from the source and `--help`, including
user filters, null vendor short names, role matching, enabled-only PANDA
attributes, optional vendor values, email affixes, manager resolution, and LDIF
modify operations. Explain where account and assignment counts can differ.

Use English, relative Markdown links, and copyable shell examples with fictitious
credentials and a clearly identified real-domain placeholder. Keep shared setup
in one place; link to it rather than repeating option explanations. Preserve
useful existing format and failure details in the reference, without retaining
historical implementation narratives or repetition.

Do not change scripts, generated reports, credentials, or the user's `.gitignore`.
Do not call the live API or IdM. Do not add behavior tests for prose changes.

## Verification

Check all eight CLI help outputs against the documented options, validate local
links and section anchors, and syntax-check shell examples without executing API
requests or modifying reports. Review the final diff for factual accuracy and
scope. The exact wording and section arrangement are implementation choices.
