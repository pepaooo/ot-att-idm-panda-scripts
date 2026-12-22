# README and Script Reference Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the long README with a concise introduction and a complete linked script reference.

**Architecture:** Keep shared setup and a common workflow in the README; put detailed command documentation in one reference guide. Derive examples and option descriptions from the current scripts and preserve useful existing documentation.

**Tech Stack:** Markdown, Python CLI help, Bash syntax validation.

**Spec:** `docs/superpowers/specs/2026-12-22-documentation-reorganization-design.md`

## Global Constraints

- Work in this session on the existing main branch.
- Change documentation only; preserve scripts, reports, credentials, and the user's `.gitignore` edits.
- Use English, relative links, fictitious credentials, and a clearly identified real-domain placeholder.
- Do not call the live API or IdM, execute examples against existing reports, or add behavior tests for prose.
- Aim for about 150 README lines; document all eight commands and both shared helper modules.

## Review Focus

- Document exact option spelling and defaults, including all shared exporter options.
- Keep the full users export separate from filtered examples that could overwrite provisioning input.
- Explain unmapped users, disabled users, and optional attributes accurately.
- Preserve delimiter/header requirements, output locations, and failure limitations.
- Ensure examples, local links, and anchors resolve correctly from each document.

### Task 1: Reorganize and verify operator documentation

**Files:**
- Modify: `README.md`
- Create: `docs/script-reference.md`

**Interfaces:**
- Consumes: the existing README, source code, and the eight scripts' `--help` output.
- Produces: a concise README linking to complete documentation for each command.

- [x] Read the existing README and inspect all eight commands' help and relevant source. Inventory options, input schemas, outputs, and behavior that must remain documented.
- [x] Write `docs/script-reference.md` with shared exporter authentication/URL options; a section for each command with inputs, outputs, parameters, examples, and relevant failure behavior; operational and test guidance; and helper-module descriptions.
- [x] Rewrite `README.md` around purpose, requirements, linked script overview, credentials setup, and a short export-to-provisioning workflow. Move detailed rules into the reference and remove repetition.
- [x] Verify that every CLI option is documented; check relative links and anchors; parse Bash examples with `bash -n` without executing them; and inspect the diff for documentation-only scope.
- [x] Obtain one independent documentation review against the scripts and resolve factual issues. Repeat checks only where fixes require it.
- [x] Report the changed documents and verification results. Leave changes reviewable without staging unrelated files; do not invent Git author configuration if none exists.

No automated behavior tests are added: CLI inspection, documentation checks, and review provide the relevant validation for this change.
