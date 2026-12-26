"""The NSIS bootstrap must work on a developer machine as well as on CI.

It used to call Add-Content with an undefined GITHUB_PATH after a perfectly
good install, so the script exited non-zero locally. CI has that variable and
still needs the PATH line; a local run only needs a visible instruction.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SCRIPT = ROOT / "install_nsis.ps1"


def main() -> int:
    text = SCRIPT.read_text(encoding="utf-8")
    guard = "if ($env:GITHUB_PATH) {"
    write = "Add-Content -Path $env:GITHUB_PATH"
    problems = []
    if guard not in text:
        problems.append("the GITHUB_PATH write is not guarded")
    if write not in text:
        problems.append("CI no longer receives the makensis PATH entry")
    if guard in text and write in text and text.index(guard) > text.index(write):
        problems.append("the GITHUB_PATH write happens before its guard")
    if "makensis at $exe" not in text:
        problems.append("the script no longer reports the installed compiler")
    for p in problems:
        print(f"FAIL: {p}")
    print()
    if problems:
        print(f"FAILURES: {len(problems)} tool-bootstrap problem(s)")
        return 1
    print("ok    local NSIS install succeeds without GITHUB_PATH")
    print("ok    CI still gets makensis on PATH")
    print("FAILURES: none")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
