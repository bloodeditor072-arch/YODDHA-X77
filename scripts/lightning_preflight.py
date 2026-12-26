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

    # Resolve the known Teamspace directly under the confirmed organization.
    # Listing APIs can omit organization-owned spaces; direct lookup is the
    # documented SDK path and does not create a Teamspace.
    try:
        if args.org:
            org = Organization(args.org)
            print(f"Organization resolved: {org.name}")
            teamspace = Teamspace(args.teamspace, owner=org)
        else:
            teamspace = Teamspace(args.teamspace)
        print(f"Teamspace resolved: {teamspace.name}")
        owner = getattr(teamspace, "owner", None)
        if owner is not None:
            print(f"Teamspace owner: {getattr(owner, 'name', 'unknown')}")
    except Exception as exc:
        print(
            f"ERROR: Direct Teamspace lookup failed for "
            f"'{args.org}/{args.teamspace}': {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        try:
            print("Visible Organizations:")
            for item in Organization.list():
                print(f"- {item.name}")
        except Exception as list_exc:
            print(f"WARNING: Organization listing failed: {type(list_exc).__name__}: {list_exc}")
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
