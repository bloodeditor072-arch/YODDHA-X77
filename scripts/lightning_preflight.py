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

        # Organization-owned Teamspaces must be discovered through each
        # Organization. Teamspace.list() alone only lists memberships and can
        # omit organization-owned spaces in some account configurations.
        organizations = list(Organization.list())
    except Exception as exc:
        print(
            f"ERROR: Could not list Lightning Organizations: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 1

    print("Operation: READ-ONLY (no Studio start, no GPU allocation, no Job submission)")
    print("Organizations visible to this API key:")
    found_teamspaces = []
    for org in organizations:
        try:
            spaces = list(org.teamspaces)
        except Exception as exc:
            print(
                f"WARNING: Could not list Teamspaces for organization "
                f"'{getattr(org, 'name', 'unknown')}': {type(exc).__name__}: {exc}",
                file=sys.stderr,
            )
            continue
        print(f"- Organization: {org.name}")
        for space in spaces:
            print(f"  - Teamspace: {space.name}")
            found_teamspaces.append((org, space))

    # Also inspect directly listed memberships, including user-owned spaces.
    try:
        for space in Teamspace.list():
            if not any(existing.name == space.name for _, existing in found_teamspaces):
                owner = getattr(space, "owner", None)
                print(f"- Teamspace: {getattr(owner, 'name', 'unknown')}/{space.name}")
                found_teamspaces.append((owner, space))
    except Exception as exc:
        print(f"WARNING: Teamspace.list() failed: {type(exc).__name__}: {exc}", file=sys.stderr)

    matches = [(owner, space) for owner, space in found_teamspaces if space.name == args.teamspace]
    if not matches:
        print(
            f"ERROR: Teamspace '{args.teamspace}' is not visible to this API key.",
            file=sys.stderr,
        )
        return 1

    for owner, teamspace in matches:
        owner_name = getattr(owner, "name", "unknown")
        print(f"Selected Teamspace: {owner_name}/{teamspace.name}")
        try:
            studios = list(teamspace.studios)
        except Exception as exc:
            print(
                f"ERROR: Could not list Studios in '{teamspace.name}': "
                f"{type(exc).__name__}: {exc}",
                file=sys.stderr,
            )
            return 1

        for studio in studios:
            print(f"Studio: {studio.name} | status={studio.status}")

        studio = next((item for item in studios if item.name == args.studio), None)
        if studio is not None:
            print(f"SUCCESS: Found Studio '{studio.name}' with status={studio.status}.")
            return 0

    print(
        f"ERROR: Studio '{args.studio}' was not found in Teamspace '{args.teamspace}'.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
