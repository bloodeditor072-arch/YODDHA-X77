"""Read-only Lightning AI account preflight. Never starts or switches compute."""
from __future__ import annotations

import argparse
import os
import sys


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--org", default=os.getenv("LIGHTNING_ORG", "bloodeditor072"))
    parser.add_argument("--teamspace", default=os.getenv("LIGHTNING_TEAMSPACE", ""))
    parser.add_argument("--studio", default=os.getenv("LIGHTNING_STUDIO", "scratch-studio-devbox"))
    args = parser.parse_args()

    if not os.getenv("LIGHTNING_API_KEY", "").strip():
        print("ERROR: LIGHTNING_API_KEY is missing.", file=sys.stderr)
        return 2
    if not os.getenv("LIGHTNING_USER_ID", "").strip():
        print("ERROR: LIGHTNING_USER_ID is missing. Add it as a GitHub Actions secret.", file=sys.stderr)
        return 2
    if not args.teamspace.strip():
        print("ERROR: Exact Lightning Teamspace name is required; it cannot be inferred from the org or Studio name.", file=sys.stderr)
        return 2

    try:
        from lightning_sdk import Teamspace
        teamspace = Teamspace(args.teamspace.strip(), org=args.org.strip())
        studios = list(teamspace.studios)
    except Exception as exc:
        print(f"ERROR: Could not read Lightning Teamspace/studios: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    print(f"Lightning organization: {args.org}")
    print(f"Lightning Teamspace: {teamspace.name}")
    print("Operation: READ-ONLY (no Studio start, no GPU allocation, no Job submission)")
    for studio in studios:
        print(f"Studio: {studio.name} | status={studio.status}")
    match = next((studio for studio in studios if studio.name == args.studio), None)
    if match is None:
        print(f"ERROR: Studio '{args.studio}' was not found in this Teamspace.", file=sys.stderr)
        return 1
    print(f"SUCCESS: Found requested Studio '{match.name}' with status={match.status}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
