"""Read-only Lightning AI account preflight. Never starts or switches compute."""
from __future__ import annotations

import argparse
import os
import sys


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--org", default=os.getenv("LIGHTNING_ORG", ""))
    parser.add_argument("--teamspace", default=os.getenv("LIGHTNING_TEAMSPACE", "default-project"))
    parser.add_argument("--studio", default=os.getenv("LIGHTNING_STUDIO", "Yoddha X77"))
    args = parser.parse_args()

    if not os.getenv("LIGHTNING_API_KEY", "").strip():
        print("ERROR: LIGHTNING_API_KEY is missing from GitHub Actions secrets.", file=sys.stderr)
        return 2

    try:
        from lightning_sdk import Organization, Teamspace
    except Exception as exc:
        print(f"ERROR: Could not import Lightning SDK: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    print("Operation: READ-ONLY (no Studio start, no GPU allocation, no Job submission)")
    print(f"Requested Organization: {args.org or '(not specified)'}")
    print(f"Requested Teamspace: {args.teamspace}")
    print(f"Requested Studio: {args.studio}")

    # Resolve Teamspaces from the owning Organization's authoritative list.
    try:
        if args.org:
            org = Organization(args.org)
            print(f"Organization resolved: {org.name}")
            teamspaces = list(org.teamspaces)
        else:
            teamspaces = list(Teamspace.list())

        for item in teamspaces:
            owner = getattr(item, "owner", None)
            owner_name = getattr(owner, "name", "unknown") if owner is not None else "unknown"
            print(f"Available Teamspace: {item.name} | owner={owner_name}")

        teamspace = next((item for item in teamspaces if item.name == args.teamspace), None)
        if teamspace is None:
            print(
                f"ERROR: Teamspace '{args.teamspace}' was not returned for "
                f"Organization '{args.org}'. Check whether the Teamspace belongs "
                f"to this Organization or to the personal account.",
                file=sys.stderr,
            )
            return 1

        print(f"Teamspace resolved: {teamspace.name}")
    except Exception as exc:
        print(
            f"ERROR: Could not list Teamspaces for "
            f"'{args.org or 'authenticated user'}': {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 1

    try:
        studios = list(teamspace.studios)
    except Exception as exc:
        print(
            f"ERROR: Could not list Studios in '{args.teamspace}': "
            f"{type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 1

    for studio in studios:
        print(f"Studio: {studio.name} | status={studio.status}")

    studio = next((item for item in studios if item.name == args.studio), None)
    if studio is None:
        print(
            f"ERROR: Studio '{args.studio}' was not found in Teamspace '{args.teamspace}'.",
            file=sys.stderr,
        )
        return 1

    print(f"SUCCESS: Found Studio '{studio.name}' with status={studio.status}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
