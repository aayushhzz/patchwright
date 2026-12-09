"""Repository-confined tools: list, search, read, edit, and run the check command."""
from __future__ import annotations

import fnmatch
import os
import re
import subprocess
from dataclasses import dataclass, field

MAX_READ_CHARS = 20_000
MAX_LIST = 300
MAX_SEARCH_HITS = 60
MAX_CHECK_OUTPUT = 4_000
CHECK_TIMEOUT_S = 120
SKIP_DIRS = {
    ".git", ".claude", "node_modules", "__pycache__", ".venv", "venv",
    ".pytest_cache", ".mypy_cache", ".ruff_cache", "dist", "build", ".tox",
}
SKIP_FILES = {".DS_Store"}


SECRET_PATTERNS = [
    # PEM private key blocks (multi-line), before anything that could split them.
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S), "[REDACTED]"),
    # Prefixed env vars such as OPENAI_API_KEY=... or DB_PASSWORD=...
    (re.compile(r"(\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*_(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD)\s*=\s*)\S+"), r"\1[REDACTED]"),
    # JSON string values for secret-named keys.
    (re.compile(r'(?i)("(?:api[_-]?key|token|secret|password|passwd)"\s*:\s*)"[^"]*"'), r'\1"[REDACTED]"'),
    (re.compile(r"(?i)\b(api[_-]?key|token|secret|password)(\s*[=:]\s*)\S+"), r"\1\2[REDACTED]"),
    (re.compile(r"(?i)(\bbearer\s+)[A-Za-z0-9._~+/=-]+"), r"\1[REDACTED]"),
    # Provider tokens.
    (re.compile(r"sk-[A-Za-z0-9_-]{8,}"), "[REDACTED]"),
    (re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"), "[REDACTED]"),
    (re.compile(r"github_pat_[A-Za-z0-9_]{20,}"), "[REDACTED]"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "[REDACTED]"),
    (re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"), "[REDACTED]"),
]


def redact(text: str) -> str:
    for pattern, repl in SECRET_PATTERNS:
        text = pattern.sub(repl, text)
    return text


class ToolError(Exception):
    """A tool misuse. The message goes back to the model; the run continues."""


@dataclass
class CheckResult:
    command: str
    exit_code: int
    output: str

    @property
    def passed(self) -> bool:
        return self.exit_code == 0


def dirty_paths(root: str) -> set[str]:
    """Paths with uncommitted changes (tracked or untracked). Raises if root is not a Git repo."""
    p = subprocess.run(
        ["git", "-C", root, "status", "--porcelain", "-z", "--untracked-files=all"],
        capture_output=True, text=True,
    )
    if p.returncode != 0:
        raise RuntimeError(p.stderr.strip() or f"{root} is not a Git repository")
    paths: set[str] = set()
    entries = p.stdout.split("\0")
    i = 0
    while i < len(entries):
        entry = entries[i]
        i += 1
        if len(entry) < 4:
            continue
        status, path = entry[:2], entry[3:]
        paths.add(path)
        if "R" in status or "C" in status:  # renames/copies carry the source path as the next entry
            if i < len(entries):
                paths.add(entries[i])  # the old name is dirty too: a file renamed away must not be recreated
            i += 1
    return paths


@dataclass
class Workspace:
    root: str
    check_command: list[str]
    preexisting_dirty: set[str] = field(default_factory=set)
    protected: set[str] = field(default_factory=set)  # repo-relative paths the agent may not write (the --log file)
    allow_dirty: bool = False
    checks: list[CheckResult] = field(default_factory=list)
    changed: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        self.root = os.path.realpath(self.root)

    def resolve(self, rel: str) -> str:
        if not isinstance(rel, str) or not rel or os.path.isabs(rel) or "\x00" in rel:
            raise ToolError(f"invalid path: {rel!r}")
        full = os.path.realpath(os.path.join(self.root, rel))
        if os.path.commonpath([self.root, full]) != self.root:
            raise ToolError(f"path escapes the repository: {rel}")
        return full

    def rel(self, full: str) -> str:
        return os.path.relpath(full, self.root).replace(os.sep, "/")

    def _inside(self, full: str) -> bool:
        # shortcut: resolves every symlink per file, fine for repo-sized trees; a cached check would be faster
        return os.path.commonpath([self.root, os.path.realpath(full)]) == self.root

    def list_files(self, pattern: str = "*") -> str:
        out: list[str] = []
        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and self._inside(os.path.join(dirpath, d)))
            for name in sorted(filenames):
                if not self._inside(os.path.join(dirpath, name)):
                    continue  # a symlink escaping the repo is not listed
                rel = self.rel(os.path.join(dirpath, name))
                if fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(name, pattern):
                    out.append(rel)
                    if len(out) >= MAX_LIST:
                        return "\n".join(out) + f"\n... truncated at {MAX_LIST} files"
        return "\n".join(out) or "(no files matched)"

    def search(self, text: str) -> str:
        if not text:
            raise ToolError("search text must not be empty")
        hits: list[str] = []
        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and self._inside(os.path.join(dirpath, d)))
            for name in sorted(filenames):
                if name in SKIP_FILES:
                    continue
                full = os.path.join(dirpath, name)
                if not self._inside(full):
                    continue  # a symlink escaping the repo is never read
                try:
                    with open(full, encoding="utf-8") as f:
                        for lineno, line in enumerate(f, 1):
                            if text in line:
                                hits.append(f"{self.rel(full)}:{lineno}: {line.rstrip()[:200]}")
                                if len(hits) >= MAX_SEARCH_HITS:
                                    return "\n".join(hits) + "\n... truncated"
                except (UnicodeDecodeError, OSError):
                    continue
        return "\n".join(hits) or "(no matches)"

    def read_file(self, path: str) -> str:
        full = self.resolve(path)
        if not os.path.isfile(full):
            raise ToolError(f"not a file: {path}")
        with open(full, encoding="utf-8", errors="replace") as f:
            text = f.read(MAX_READ_CHARS + 1)
        if len(text) > MAX_READ_CHARS:
            return text[:MAX_READ_CHARS] + "\n... truncated"
        return text

    def _writable(self, full: str) -> str:
        rel = self.rel(full)
        # casefold: .GIT or .Git reach the same directory on case-insensitive filesystems
        if rel.casefold() == ".git" or rel.casefold().startswith(".git/"):
            raise ToolError("the .git directory is not writable")
        if rel in self.protected:
            raise ToolError(f"{rel} is the execution log; the agent may not edit it")
        # casefold: on case-insensitive filesystems "NOTES.txt" and "notes.txt" are the same file
        if not self.allow_dirty and rel.casefold() in {p.casefold() for p in self.preexisting_dirty}:
            raise ToolError(f"{rel} had uncommitted changes before this run; refusing to overwrite them")
        return rel

    def write_file(self, path: str, content: str) -> str:
        full = self.resolve(path)
        rel = self._writable(full)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as f:
            f.write(content)
        self.changed.add(rel)
        return f"wrote {len(content)} chars to {rel}"

    def edit_file(self, path: str, old: str, new: str) -> str:
        full = self.resolve(path)
        rel = self._writable(full)
        if not os.path.isfile(full):
            raise ToolError(f"not a file: {path}")
        if not old:
            raise ToolError("old must not be empty; use write_file to replace a whole file")
        if old == new:
            raise ToolError("new must differ from old; nothing changed")
        with open(full, encoding="utf-8") as f:
            text = f.read()
        count = text.count(old)
        if count == 0:
            raise ToolError(f"old text not found in {rel}")
        if count > 1:
            raise ToolError(f"old text matches {count} times in {rel}; include more surrounding context")
        with open(full, "w", encoding="utf-8") as f:
            f.write(text.replace(old, new, 1))
        self.changed.add(rel)
        return f"edited {rel}"

    def run_check(self) -> CheckResult:
        cmd = " ".join(self.check_command)
        try:
            p = subprocess.run(self.check_command, cwd=self.root, capture_output=True, text=True,
                               timeout=CHECK_TIMEOUT_S)
            exit_code, output = p.returncode, (p.stdout or "") + (p.stderr or "")
        except subprocess.TimeoutExpired as e:
            # keep what the check printed before it was killed; the timeout may hand back bytes
            partial = "".join(x.decode(errors="replace") if isinstance(x, bytes) else (x or "")
                              for x in (e.stdout, e.stderr))
            exit_code, output = 124, f"{partial}\ntimed out after {CHECK_TIMEOUT_S}s"
        except OSError as e:
            exit_code, output = 127, f"could not start check: {e}"
        result = CheckResult(cmd, exit_code, redact(output)[-MAX_CHECK_OUTPUT:])
        self.checks.append(result)
        return result
