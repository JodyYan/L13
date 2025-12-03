# Project Rules

## Change Numbering Rule

- **Rule:** Change identifiers should use a two-digit auto-increment prefix followed by a dash, starting from `01-` (for example: `01-Add-login`, `02-Fix-typo`).

- **Behavior:** When creating a new change entry, the prefix increments by one and is zero-padded to two digits (01, 02, 03, ... 10, 11, ...).

- **Example:**
  - First change: `01-Initial-setup`
  - Second change: `02-Add-readme`

- **Automation (optional):** Use a simple script or commit hook to read the highest existing prefix and create the next one. A minimal example (conceptual):

```sh
# find highest numeric prefix in CHANGELOG or directory names, then increment
last=$(ls | grep -E '^[0-9]{2}-' | sed -E 's/^([0-9]{2})-.*/\1/' | sort -n | tail -1)
next=$(printf "%02d" $((10#$last + 1)))
echo "${next}-Your-change-title"
```

- **Notes:**
  - Keep the two-digit zero-padding so sorting remains lexical.
  - If you want the sequence to reset in some contexts (e.g., per-release), document that policy here and adjust automation accordingly.
