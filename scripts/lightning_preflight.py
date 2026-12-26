"""Read-only Lightning AI account preflight. Never starts or switches compute."""
from __future__ import annotations

import argparse
import os
import sys


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--teamspace", default=os.getenv("LIGHTNING_TEAMSPACE", "bloodeditor072"))
    parser.add_argument("--studio", default=os.getenv("LIGHTNING_STUDIO", "scratch-studio-devbox"))
    args = parser.parse_args()

    if not os.getenv("LIGHTNING_API_KEY", "").strip():
        print("ERROR: LIGHTNING_API_KEY is missing from GitHub Actions secrets.", file=sys.stderr)
        return 2
    if not args.teamspace.strip():
        print("ERROR: LIGHTNING_TEAMSPACE is empty.", file=sys.stderr)
        return 2

    try:
        from lightning_sdk import Teamspace

        # Discover teamspaces visible to this API key. Do not assume the owner
        # is an Organization: Lightning accounts may own a Teamspace as a User.
        available = list(Teamspace.list())
    except Exception as exc:
        print(
            f"ERROR: Could not list Teamspaces for this Lightning API key: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 1

    print("Operation: READ-ONLY (no Studio start, no GPU allocation, no Job submission)")
    matches = [item for item in available if item.name == args.teamspace.strip()]
    if not matches:
        print(f"ERROR: Teamspace '{args.teamspace}' was not found for this API key.", file=sys.stderr)
        print("Teamspaces visible to this key:", file=sys.stderr)
        for item in available:
            owner = getattr(item, "owner", None)
            owner_name = getattr(owner, "name", "unknown")
            print(f"- {owner_name}/{item.name}", file=sys.stderr)
        return 1

    for teamspace in matches:
        owner = getattr(teamspace, "owner", None)
        owner_name = getattr(owner, "name", "unknown")
        print(f"Lightning Teamspace: {owner_name}/{teamspace.name}")
        try:
            studios = list(teamspace.studios)
        except Exception as exc:
            print(
                f"ERROR: Could not list Studios in '{teamspace.name}': {type(exc).__name__}: {exc}",
                file=sys.stderr,
            )
            return 1

        for studio in studios:
            print(f"Studio: {studio.name} | status={studio.status}")

        match = next((studio for studio in studios if studio.name == args.studio), None)
        if match is not None:
            print(f"SUCCESS: Found Studio '{match.name}' with status={match.status}.")
            return 0

    print(f"ERROR: Studio '{args.studio}' was not found in Teamspace '{args.teamspace}'.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
