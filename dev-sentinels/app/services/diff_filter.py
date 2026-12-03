"""Select file patches for review without rewriting their headers or hunks."""

import re
from pathlib import PurePosixPath

LOCKFILES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock"}
HUNK = re.compile(r"^@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@")


def _excluded(path: str) -> bool:
    file = PurePosixPath(path.split("\t", 1)[0].strip('"'))
    return file.name in LOCKFILES or file.name.endswith(".min.js") or "dist" in file.parts[:-1]


def filter_review_diff(text: str) -> str:
    lines = text.splitlines(keepends=True)
    kept = []
    start = 0
    path = ""
    git_header = False
    old_left = new_left = 0
    for i, line in enumerate(lines):
        if old_left or new_left:
            if line.startswith((" ", "-")):
                old_left -= 1
            if line.startswith((" ", "+")):
                new_left -= 1
            continue
        hunk = HUNK.match(line)
        if hunk:
            old_left, new_left = (int(count or 1) for count in hunk.groups())
            continue

        if line.startswith("diff --git "):
            if not _excluded(path):
                kept.extend(lines[start:i])
            start = i
            # Mode-only and binary patches may have no ---/+++ file headers.
            path = re.split(r' (?="?b/)', line.rstrip("\r\n"), maxsplit=1)[-1]
            git_header = True
        elif line.startswith(("rename to ", "copy to ")):
            path = line.split(" ", 2)[2].rstrip("\r\n")
        elif line.startswith("--- ") and i + 1 < len(lines) and lines[i + 1].startswith("+++ "):
            if not git_header:
                if not _excluded(path):
                    kept.extend(lines[start:i])
                start = i
            old = line[4:].rstrip("\r\n")
            new = lines[i + 1][4:].rstrip("\r\n")
            path = old if new.split("\t", 1)[0] == "/dev/null" else new
            git_header = False

    if not _excluded(path):
        kept.extend(lines[start:])
    return "".join(kept)
