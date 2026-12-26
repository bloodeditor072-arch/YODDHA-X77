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

    # Search both the Organization's Teamspaces and all Teamspaces visible
    # to the authenticated user. The requested Teamspace may be personal-owned.
    try:
        org_teamspaces = []
        if args.org:
            org = Organization(args.org)
            print(f"Organization resolved: {org.name}")
            org_teamspaces = list(org.teamspaces)
            for item in org_teamspaces:
                owner = getattr(item, "owner", None)
                owner_name = getattr(owner, "name", "unknown") if owner is not None else "unknown"
                print(f"Organization Teamspace: {item.name} | owner={owner_name}")

        user_teamspaces = list(Teamspace.list())
        for item in user_teamspaces:
            owner = getattr(item, "owner", None)
            owner_name = getattr(owner, "name", "unknown") if owner is not None else "unknown"
            print(f"Visible Teamspace: {item.name} | owner={owner_name}")

        org_matches = [item for item in org_teamspaces if item.name == args.teamspace]
        user_matches = [item for item in user_teamspaces if item.name == args.teamspace]
        if org_matches:
            teamspace = org_matches[0]
        elif user_matches:
            teamspace = user_matches[0]
        else:
            available = sorted({item.name for item in org_teamspaces + user_teamspaces})
            print(
                f"ERROR: Teamspace '{args.teamspace}' was not found. "
                f"Visible names: {', '.join(available) if available else '(none)'}.",
                file=sys.stderr,
            )
            return 1

        print(f"Teamspace resolved: {teamspace.name}")
    except Exception as exc:
        print(
            f"ERROR: Could not enumerate Teamspaces: {type(exc).__name__}: {exc}",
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
