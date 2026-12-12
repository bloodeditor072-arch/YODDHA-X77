import argparse
import json
import sys

from yoddha.config import Settings
from yoddha.errors import PipelineError
from yoddha.pipeline import run_pipeline


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Produce and optionally publish a Nepali story video.")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--dry-run", action="store_true", help="Render a synthetic preview without API calls.")
    modes.add_argument("--production", action="store_true", help="Generate a real video without publishing it.")
    modes.add_argument("--publish", action="store_true", help="Publish to configured YouTube and TikTok accounts.")
    arguments = parser.parse_args(argv)
    dry_run = not (arguments.production or arguments.publish)
    settings = Settings.from_env(dry_run=dry_run)
    try:
        result = run_pipeline(settings, publish=arguments.publish)
    except PipelineError as error:
        print(f"yoddha: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
