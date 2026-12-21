"""`uv run kohda-theme …`: copy the app frontend's theme into the agent folder. Run from kohda/.

  scan --frontend ../frontend [--agent-dir PATH] [--dry-run] [--force]
        read the frontend's theme and write <agent folder>/THEME.md (see docs/theme-installation.md)

Exit codes: 0 written (or printed with --dry-run), 1 no theme found (define one in the frontend first),
2 bad option, missing folder or a file that can't be read.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from kohda.theme.scan import ThemeError, scan


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="kohda-theme", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan", help="read the frontend's theme and write THEME.md")
    s.add_argument("--frontend", required=True, help="the frontend folder, relative to where you run this (kohda/)")
    s.add_argument("--agent-dir", default=None, help="the agent folder to write THEME.md into (default KOHDA_AGENT_DIR)")
    s.add_argument("--dry-run", action="store_true", help="print THEME.md and change nothing")
    s.add_argument("--force", action="store_true", help="overwrite values listed in `locked` too")
    args = p.parse_args(argv)

    if args.agent_dir:
        agent_dir = Path(args.agent_dir)
    else:
        from kohda.core.config import settings

        agent_dir = settings().agent_path
    try:
        result = scan(Path(args.frontend), agent_dir, force=args.force, shown_as=args.frontend)
    except ThemeError as e:
        print(f"kohda-theme: {e}", file=sys.stderr)
        return e.exit_code

    if args.dry_run:
        print(result.text, end="")
        print(f"\n(dry run: {result.path} not written)", file=sys.stderr)
        return 0
    result.path.write_text(result.text)
    light = result.data["light"]
    print(f"Wrote {result.path}")
    print(f"  accent {light['accent']}  header {light['header']}  background {light['background']}  "
          f"foreground {light['foreground']}" + ("  + dark mode" if "dark" in result.data else ""))
    print("  Read the notes at the end of the file, then restart Kohda.")
    return 0


def run() -> None:
    sys.exit(main())
