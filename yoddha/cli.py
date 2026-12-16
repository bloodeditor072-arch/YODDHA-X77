import argparse
import json
import sys

from yoddha.config import Settings
from yoddha.errors import PipelineError
from yoddha.pipeline import run_pipeline


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate a Nepali story video and automatically publish it to YouTube."
    )
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--dry-run", action="store_true", help="Render a synthetic preview without API calls or upload.")
    modes.add_argument("--production", action="store_true", help="Generate a real video without uploading it.")
    modes.add_argument("--publish", action="store_true", help="Explicitly publish the finished video (also the default behavior).")
    arguments = parser.parse_args(argv)
    dry_run = arguments.dry_run
    publish = not (arguments.dry_run or arguments.production)
    settings = Settings.from_env(dry_run=dry_run)
    try:
        result = run_pipeline(settings, publish=publish)
    except PipelineError as error:
        print(f"yoddha: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
