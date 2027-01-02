"""Orchestrate the Wan2.1 Kaggle GPU worker and validate every returned scene."""
from __future__ import annotations
import hashlib, json, os, re, shutil, subprocess, time
from pathlib import Path
from typing import Any, Mapping

from yoddha.errors import PipelineError


def missing_kaggle_credentials(environ: Mapping[str, str] | None = None) -> list[str]:
    values = os.environ if environ is None else environ
    # Kaggle CLI v2 accepts either a modern KGAT_ API token or the legacy
    # username/key pair. Do not require both authentication formats.
    if values.get("KAGGLE_API_TOKEN", "").strip():
        return []
    return [
        name for name in ("KAGGLE_USERNAME", "KAGGLE_KEY")
        if not values.get(name, "").strip()
    ]


def require_kaggle_credentials(environ: Mapping[str, str] | None = None) -> None:
    missing = missing_kaggle_credentials(environ)
    if missing:
        names = ", ".join(missing)
        raise PipelineError(
            f"Kaggle GPU generation is not configured: missing {names} "
            "or KAGGLE_API_TOKEN. Set credentials locally or as GitHub Actions "
            "repository secrets; never commit or print their values. "
            "See PRODUCTION_SETUP.md."
        )


def kaggle_cli_environment(
    environ: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Select one supported Kaggle auth format and remove conflicting values."""
    values = dict(os.environ if environ is None else environ)
    require_kaggle_credentials(values)
    api_token = values.get("KAGGLE_API_TOKEN", "").strip()
    if api_token:
        values["KAGGLE_API_TOKEN"] = api_token
        values.pop("KAGGLE_USERNAME", None)
        values.pop("KAGGLE_KEY", None)
    else:
        values["KAGGLE_USERNAME"] = values["KAGGLE_USERNAME"].strip()
        values["KAGGLE_KEY"] = values["KAGGLE_KEY"].strip()
    return values


def redact_kaggle_output(
    output: str, environ: Mapping[str, str] | None = None
) -> str:
    values = os.environ if environ is None else environ
    for name in ("KAGGLE_API_TOKEN", "KAGGLE_KEY", "KAGGLE_USERNAME"):
        secret = values.get(name, "")
        trimmed_secret = secret.strip()
        if trimmed_secret:
            output = output.replace(secret, "[REDACTED]")
            if trimmed_secret != secret:
                output = output.replace(trimmed_secret, "[REDACTED]")
    return output


def validate_free_kaggle_kernel_config(
    project_root: Path,
    kernel_id: str,
    story_dataset_id: str,
    worker_dataset_id: str,
) -> None:
    kernel_dir = project_root / "kaggle/yoddha-animal-scenes"
    metadata_path = kernel_dir / "kernel-metadata.json"
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise PipelineError(
            f"Unable to read Kaggle kernel configuration: {metadata_path}"
        ) from error
    if not isinstance(metadata, dict):
        raise PipelineError("Kaggle kernel metadata must be a JSON object")
    if metadata.get("id") != kernel_id:
        raise PipelineError(
            f"Kaggle kernel metadata ID does not match configured kernel {kernel_id}"
        )
    if str(metadata.get("enable_gpu", "")).lower() != "true":
        raise PipelineError("Kaggle production kernel must explicitly enable its GPU.")
    if metadata.get("machine_shape") != "NvidiaTeslaT4":
        raise PipelineError(
            "Kaggle production kernel must use the configured NvidiaTeslaT4 only. "
            "Refusing alternate or potentially paid GPU machine shapes."
        )
    if metadata.get("kernel_type") != "notebook":
        raise PipelineError("Kaggle production kernel must remain a notebook.")
    code_file = metadata.get("code_file")
    if not isinstance(code_file, str) or not (kernel_dir / code_file).is_file():
        raise PipelineError("Kaggle production notebook file is missing.")
    expected_datasets = {story_dataset_id, worker_dataset_id}
    actual_sources = metadata.get("dataset_sources")
    if (
        not isinstance(actual_sources, list)
        or len(actual_sources) != len(expected_datasets)
        or set(actual_sources) != expected_datasets
    ):
        raise PipelineError(
            "Kaggle production kernel must use only the configured story and worker datasets."
        )


class KaggleWanVideoProvider:
    def __init__(self, project_root: Path | None = None, timeout_seconds: int | None = None):
        self.root = (project_root or Path.cwd()).resolve()
        configured_timeout = os.environ.get("YODDHA_KAGGLE_TIMEOUT_SECONDS", "9000")
        self.timeout_seconds = timeout_seconds if timeout_seconds is not None else int(configured_timeout)
        self.kernel_id = os.environ.get("YODDHA_KAGGLE_KERNEL", "sandysharma1/yoddha-x77-animal-scene-generator")
        self.dataset_id = os.environ.get("YODDHA_KAGGLE_DATASET", "sandysharma1/yoddha-story")
        self.worker_dataset_id = os.environ.get("YODDHA_KAGGLE_WORKER_DATASET", "sandysharma1/yoddha-worker")
        self.cli = os.environ.get("KAGGLE_CLI", "kaggle")

    def validate_free_gpu_configuration(self) -> None:
        validate_free_kaggle_kernel_config(
            self.root,
            self.kernel_id,
            self.dataset_id,
            self.worker_dataset_id,
        )

    def _run(self, args: list[str], *, timeout: int = 1800) -> str:
        original_env = os.environ.copy()
        env = kaggle_cli_environment(original_env)
        result = subprocess.run([self.cli, *args], cwd=self.root, env=env, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
        output = redact_kaggle_output(result.stdout, original_env)
        if result.returncode:
            raise RuntimeError(f"Kaggle command failed ({' '.join(args)}):\n{output[-12000:]}")
        return output

    def _run_readonly_with_retry(
        self, args: list[str], *, timeout: int = 1800, attempts: int = 3
    ) -> str:
        """Retry read-only Kaggle status/log/output calls after transient failures.

        This deliberately excludes dataset versioning and kernel pushes: retrying
        those mutations could start duplicate GPU work or consume extra quota.
        """
        if attempts < 1:
            raise ValueError("attempts must be at least 1")
        for attempt in range(1, attempts + 1):
            try:
                return self._run(args, timeout=timeout)
            except RuntimeError as error:
                message = str(error).lower()
                if any(marker in message for marker in (
                    "401", "403", "unauthorized", "forbidden",
                    "authentication", "credential",
                )):
                    raise RuntimeError(
                        "Kaggle rejected the API credentials or denied resource "
                        "access. Verify KAGGLE_API_TOKEN or the legacy "
                        "KAGGLE_USERNAME/KAGGLE_KEY pair, and access to the "
                        "configured private Kaggle resources."
                    ) from error
                if attempt == attempts:
                    raise
                delay = min(10 * (2 ** (attempt - 1)), 60)
                print(
                    f"KAGGLE READ RETRY: {' '.join(args[:2])} "
                    f"in {delay}s (attempt {attempt + 1}/{attempts})"
                )
                time.sleep(delay)
            except subprocess.TimeoutExpired:
                if attempt == attempts:
                    raise
                delay = min(10 * (2 ** (attempt - 1)), 60)
                print(
                    f"KAGGLE READ RETRY: {' '.join(args[:2])} "
                    f"in {delay}s (attempt {attempt + 1}/{attempts})"
                )
                time.sleep(delay)
        raise RuntimeError("Kaggle read retry loop ended unexpectedly")

    def generate(self, story: dict[str, Any], directory: Path) -> list[Path]:
        require_kaggle_credentials()
        self.validate_free_gpu_configuration()
        scenes = story.get("scenes")
        if not isinstance(scenes, list) or not scenes:
            raise RuntimeError("Kaggle Wan worker requires a non-empty scenes list")
        identity = story.get("character")
        if not isinstance(identity, dict):
            raise RuntimeError("Kaggle Wan worker requires registered character identity")

        # A previous GitHub run may have left this same Kaggle kernel executing.
        # Pushing it again while RUNNING can consume another batch GPU slot and
        # trigger Kaggle's account-wide session limit. Wait before submitting.
        preflight_deadline = time.monotonic() + min(self.timeout_seconds, 1800)
        while True:
            try:
                existing_status = self._run_readonly_with_retry(
                    ["kernels", "status", self.kernel_id], timeout=120
                )
            except (RuntimeError, subprocess.TimeoutExpired) as error:
                raise RuntimeError(
                    "Kaggle read-only kernel status check failed; refusing to "
                    "upload datasets or start GPU work until authentication and "
                    f"kernel access are verified: {error}"
                ) from error
            status_matches = re.findall(
                r"\b(RUNNING|QUEUED|COMPLETE|ERROR|CANCELLED|CANCELED|FAILED)\b",
                existing_status.upper(),
            )
            if not status_matches:
                raise RuntimeError(
                    "Kaggle returned an unrecognized kernel status; refusing to "
                    f"start GPU work: {existing_status[-2000:]}"
                )
            existing_terminal = status_matches[-1] if status_matches else ""
            if existing_terminal not in {"RUNNING", "QUEUED"}:
                break
            if time.monotonic() >= preflight_deadline:
                raise TimeoutError(
                    f"Existing Kaggle kernel {self.kernel_id} remained "
                    f"{existing_terminal} for 30 minutes; refusing to push a "
                    f"second GPU session. Last status: {existing_status[-4000:]}"
                )
            print(
                f"KAGGLE EXISTING SESSION: kernel is {existing_terminal}; "
                "waiting before submitting a new GPU run."
            )
            time.sleep(60)

        directory.mkdir(parents=True, exist_ok=True)
        dataset_dir = directory / ".kaggle-story-dataset"
        dataset_dir.mkdir(exist_ok=True)
        metadata_src = self.root / "kaggle-dataset-upload/yoddha-story/dataset-metadata.json"
        shutil.copy2(metadata_src, dataset_dir / "dataset-metadata.json")
        (dataset_dir / "story.json").write_text(json.dumps(story, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        self._run(["datasets", "version", "-p", str(dataset_dir), "-m", f"YODDHA story {story.get('id','daily')}", "--dir-mode", "zip"], timeout=1800)

        # The notebook imports worker.py from a separate Kaggle dataset. Version
        # that dataset from the exact repository worker before pushing the kernel;
        # otherwise Kaggle silently executes an old worker copy.
        worker_dataset = directory / ".kaggle-worker-dataset"
        worker_dataset.mkdir(exist_ok=True)
        worker_metadata = self.root / "kaggle-dataset-upload/yoddha-worker/dataset-metadata.json"
        worker_source = self.root / "kaggle/yoddha-animal-scenes/worker.py"
        if not worker_metadata.is_file() or not worker_source.is_file():
            raise RuntimeError("Kaggle worker dataset source files are missing")
        shutil.copy2(worker_metadata, worker_dataset / "dataset-metadata.json")
        shutil.copy2(worker_source, worker_dataset / "worker.py")
        self._run([
            "datasets", "version", "-p", str(worker_dataset),
            "-m", "YODDHA worker synchronized with repository",
            "--dir-mode", "zip",
        ], timeout=1800)

        kernel_dir = self.root / "kaggle/yoddha-animal-scenes"
        # Kaggle free accounts can temporarily reject a push while two batch
        # GPU sessions are still allocated. Retry only this explicit quota
        # response; never retry other push failures or start duplicate jobs.
        for push_attempt in range(1, 7):
            try:
                self._run(["kernels", "push", "-p", str(kernel_dir)], timeout=1800)
                break
            except RuntimeError as error:
                if "Maximum batch GPU session count" not in str(error) or push_attempt == 6:
                    raise
                delay = 120
                print(
                    "KAGGLE GPU QUOTA BUSY: waiting "
                    f"{delay}s before retry {push_attempt + 1}/6; "
                    "no duplicate kernel push was started."
                )
                time.sleep(delay)

        def kernel_diagnostics(status_output: str) -> str:
            """Fetch the notebook's actual execution logs when Kaggle reports failure."""
            try:
                logs = self._run_readonly_with_retry(["kernels", "logs", self.kernel_id], timeout=180)
            except (RuntimeError, subprocess.TimeoutExpired) as error:
                logs = f"Kaggle kernel logs could not be retrieved: {error}"
            return (
                "Kaggle kernel status:\n" + status_output[-12000:]
                + "\nKaggle kernel execution logs:\n" + logs[-20000:]
            )

        deadline = time.monotonic() + self.timeout_seconds
        last_status = ""
        while time.monotonic() < deadline:
            last_status = self._run_readonly_with_retry(["kernels", "status", self.kernel_id], timeout=120)
            upper = last_status.upper()
            status_matches = re.findall(
                r"\b(COMPLETE|ERROR|CANCELLED|CANCELED|FAILED)\b",
                upper,
            )
            terminal_status = status_matches[-1] if status_matches else ""
            if terminal_status == "COMPLETE":
                break
            if terminal_status in {"ERROR", "CANCELLED", "CANCELED", "FAILED"}:
                raise RuntimeError(
                    "Kaggle GPU kernel did not complete.\n"
                    + kernel_diagnostics(last_status)
                )
            time.sleep(60)
        else:
            raise TimeoutError(
                f"Kaggle GPU generation exceeded {self.timeout_seconds} seconds.\n"
                + kernel_diagnostics(last_status)
            )

        output_dir = directory / "kaggle-wan-output"
        if output_dir.exists():
            shutil.rmtree(output_dir)
        output_dir.mkdir(parents=True)
        self._run_readonly_with_retry(["kernels", "output", self.kernel_id, "-p", str(output_dir)], timeout=1800)
        manifest_path = output_dir / "yoddha-output/manifest.json"
        if not manifest_path.is_file():
            raise RuntimeError("Kaggle output is missing yoddha-output/manifest.json")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("test_mode") is not False:
            raise RuntimeError("Kaggle returned TEST_MODE output; refusing to use a partial test render")
        completed = manifest.get("completed", {})
        if len(completed) != len(scenes):
            raise RuntimeError(f"Kaggle returned {len(completed)} completed scenes for {len(scenes)} story scenes")
        motion_scores = manifest.get("motion_scores", {})
        if not isinstance(motion_scores, dict):
            raise RuntimeError("Kaggle manifest is missing per-scene motion validation")
        for index in range(1, len(scenes) + 1):
            score = motion_scores.get(f"scene-{index:03}")
            if not isinstance(score, (int, float)) or score < 2.0:
                raise RuntimeError(
                    f"Kaggle scene {index:03} has no valid motion score; "
                    "refusing still or unverified footage"
                )
        paths: list[Path] = []
        clip_hashes: dict[str, str] = {}
        for index in range(1, len(scenes) + 1):
            path = output_dir / "yoddha-output" / f"scene-{index:03}.mp4"
            if not path.is_file() or path.stat().st_size < 1024:
                raise RuntimeError(f"Kaggle scene output missing or too small: {path.name}")
            probe = subprocess.run([os.environ.get("FFPROBE", "ffprobe"), "-v", "error", "-show_entries", "format=duration:stream=codec_type,codec_name,width,height", "-of", "json", str(path)], capture_output=True, text=True)
            if probe.returncode:
                raise RuntimeError(f"ffprobe rejected Kaggle output {path.name}: {probe.stderr}")
            streams = json.loads(probe.stdout).get("streams", [])
            if not any(s.get("codec_type") == "video" and s.get("codec_name") == "h264" for s in streams):
                raise RuntimeError(f"Kaggle output is not H.264 video: {path.name}")
            try:
                clip_duration = float(json.loads(probe.stdout).get("format", {}).get("duration", 0))
            except (TypeError, ValueError, json.JSONDecodeError):
                clip_duration = 0
            if not 4.8 <= clip_duration <= 5.5:
                raise RuntimeError(
                    f"Kaggle scene {path.name} is {clip_duration:.3f}s; "
                    "expected a genuine ~5-second AI clip. Refusing to stretch, "
                    "freeze, or loop a short/test clip."
                )
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if digest in clip_hashes:
                raise RuntimeError(
                    f"Kaggle scenes {clip_hashes[digest]} and {path.name} are byte-identical; "
                    "refusing repeated footage in the final movie."
                )
            clip_hashes[digest] = path.name
            target = directory / path.name
            shutil.copy2(path, target)
            paths.append(target)
        return paths
