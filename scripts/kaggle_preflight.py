#!/usr/bin/env python3
"""Check Kaggle credential configuration without displaying credential values."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from yoddha.errors import PipelineError
from yoddha.kaggle_video import (
    KaggleWanVideoProvider,
    require_kaggle_credentials,
)


def main() -> int:
    try:
        require_kaggle_credentials()
        KaggleWanVideoProvider(
            project_root=Path(__file__).resolve().parents[1]
        ).validate_free_gpu_configuration()
    except PipelineError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print(
        "Kaggle credential values are present and the local production kernel is "
        "restricted to the NVIDIA T4 and expected datasets. Account authentication, "
        "free GPU availability, and video generation were not tested."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
