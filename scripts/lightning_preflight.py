"""Read-only Lightning AI account preflight. Never starts or switches compute."""
from __future__ import annotations

import argparse
import os
import sys


def _safe_error(error: Exception) -> str:
    message = str(error)
    key = os.getenv("LIGHTNING_API_KEY", "").strip()
    return message.replace(key, "[REDACTED]") if key else message


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read-only check of Lightning AI account, Teamspace, and Studio access."
    )
    parser.add_argument("--org", default=os.getenv("LIGHTNING_ORG", ""))
    parser.add_argument("--teamspace", default=os.getenv("LIGHTNING_TEAMSPACE", ""))
    parser.add_argument("--studio", default=os.getenv("LIGHTNING_STUDIO", ""))
    args = parser.parse_args(argv)

    if not os.getenv("LIGHTNING_API_KEY", "").strip():
        print(
            "ERROR: LIGHTNING_API_KEY is missing. Add it as a GitHub Actions "
            "repository secret; do not put the value in workflow YAML or logs.",
            file=sys.stderr,
        )
        return 2

    missing_resources = [
        name for name, value in (
            ("LIGHTNING_TEAMSPACE", args.teamspace),
            ("LIGHTNING_STUDIO", args.studio),
        ) if not value.strip()
    ]
    if missing_resources:
        print(
            "ERROR: Missing Lightning resource configuration: "
            + ", ".join(missing_resources)
            + ". Set these to the exact Teamspace and Studio names visible to "
            "the account behind LIGHTNING_API_KEY.",
            file=sys.stderr,
        )
        return 2

    try:
        from lightning_sdk import Organization, Teamspace
    except Exception as exc:
        print(
            f"ERROR: Could not import Lightning SDK: {type(exc).__name__}: "
            f"{_safe_error(exc)}",
            file=sys.stderr,
        )
        return 1

    print("Operation: READ-ONLY (no Studio start, GPU allocation, or Job submission)")
    print(f"Requested Organization: {args.org or '(personal Teamspace)'}")
    print(f"Requested Teamspace: {args.teamspace}")
    print(f"Requested Studio: {args.studio}")

    try:
        org_teamspaces = []
        if args.org:
            org = Organization(args.org)
            print(f"Organization resolved: {org.name}")
            org_teamspaces = list(org.teamspaces)

        user_teamspaces = list(Teamspace.list())
        org_matches = [item for item in org_teamspaces if item.name == args.teamspace]
        user_matches = [item for item in user_teamspaces if item.name == args.teamspace]
        if org_matches:
            teamspace = org_matches[0]
        elif user_matches:
            teamspace = user_matches[0]
        else:
            visible_count = len({
                getattr(item, "id", None) or item.name
                for item in org_teamspaces + user_teamspaces
            })
            if visible_count == 0:
                message = (
                    "No Lightning Teamspaces are visible to the configured API-key "
                    "identity. Confirm that this account belongs to the intended "
                    "organization and Teamspace, then set the exact LIGHTNING_TEAMSPACE."
                )
            else:
                message = (
                    f"Configured Teamspace '{args.teamspace}' was not found among "
                    f"{visible_count} Teamspaces visible to this identity. Set "
                    "LIGHTNING_TEAMSPACE to the exact accessible name. Resource names "
                    "are not enumerated in public workflow logs."
                )
            print(f"ERROR: {message}", file=sys.stderr)
            return 1

        print(f"Teamspace resolved: {teamspace.name}")
    except Exception as exc:
        print(
            f"ERROR: Could not enumerate Teamspaces: {type(exc).__name__}: "
            f"{_safe_error(exc)}. Verify that the API-key identity has account and "
            "organization access.",
            file=sys.stderr,
        )
        return 1

    try:
        studios = list(teamspace.studios)
    except Exception as exc:
        print(
            f"ERROR: Could not list Studios in '{args.teamspace}': "
            f"{type(exc).__name__}: {_safe_error(exc)}",
            file=sys.stderr,
        )
        return 1

    studio = next((item for item in studios if item.name == args.studio), None)
    if studio is None:
        print(
            f"ERROR: Studio '{args.studio}' was not found in Teamspace "
            f"'{args.teamspace}'. Set LIGHTNING_STUDIO to the exact accessible "
            "Studio name; Studio names are not enumerated in public workflow logs.",
            file=sys.stderr,
        )
        return 1

    print(f"SUCCESS: Found Studio '{studio.name}' with status={studio.status}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
