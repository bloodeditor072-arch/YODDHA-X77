"""Hosted AI video generation using Replicate's prediction API."""
import json
import subprocess
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from yoddha.errors import PipelineError


class ShutterVideoProvider:
    """Generate scene clips with the locally installed Shutter CLI."""

    def __init__(self, executable: str = "shutter", model: str = "wan2.1-t2v-1.3b-8bit", ffprobe: str = "ffprobe", timeout: int = 1800):
        self.executable = executable
        self.model = model
        self.ffprobe = ffprobe
        self.timeout = timeout

    def generate(self, prompt: str, destination: Path) -> Path:
        if not prompt.strip():
            raise PipelineError("Shutter scene prompt is empty")
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        prompt_file = destination.with_suffix(".prompt.txt")
        prompt_file.write_text(prompt, encoding="utf-8")
        command = [self.executable, "submit", "--model", self.model, "--prompt-file", str(prompt_file),
                   "--output", str(destination), "--width", "320", "--height", "512", "--frames", "33",
                   "--fps", "16", "--mode", "low_memory", "--wait"]
        try:
            subprocess.run(command, check=True, capture_output=True, text=True, timeout=self.timeout)
        except FileNotFoundError as error:
            raise PipelineError(f"Shutter executable is unavailable: {self.executable}") from error
        except subprocess.TimeoutExpired as error:
            raise PipelineError(f"Shutter generation timed out after {self.timeout} seconds for {destination.name}") from error
        except subprocess.CalledProcessError as error:
            detail = (error.stderr or error.stdout or str(error))[-2000:]
            raise PipelineError(f"Shutter generation failed for {destination.name}: {detail}") from error
        if not destination.is_file() or destination.stat().st_size == 0:
            raise PipelineError(f"Shutter output is missing or empty: {destination}")
        try:
            probe = subprocess.run([self.ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
                                    "stream=codec_type", "-of", "json", str(destination)],
                                   check=True, capture_output=True, text=True, timeout=30)
            streams = json.loads(probe.stdout).get("streams", [])
        except (FileNotFoundError, subprocess.CalledProcessError, subprocess.TimeoutExpired, json.JSONDecodeError) as error:
            raise PipelineError(f"Could not validate Shutter MP4 video stream: {destination}") from error
        if not streams or streams[0].get("codec_type") != "video":
            raise PipelineError(f"Shutter output contains no video stream: {destination}")
        return destination


class ReplicateVideoProvider:
    def __init__(self, token: str, version: str, api_url: str = "https://api.replicate.com/v1", timeout: int = 1800):
        self.token = token.strip()
        self.version = version.strip()
        self.api_url = api_url.rstrip("/")
        self.timeout = timeout

    def generate(self, prompt: str, destination: Path) -> Path:
        if not self.token or not self.version:
            raise PipelineError("AI video generation is unavailable: set VIDEO_API_TOKEN and VIDEO_MODEL_VERSION (Replicate version ID).")
        headers = {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"}
        request = urllib.request.Request(self.api_url + "/predictions", data=json.dumps({"version": self.version, "input": {"prompt": prompt, "aspect_ratio": "9:16"}}).encode(), headers=headers, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                job = json.loads(response.read().decode())
            if job.get("status") in {"failed", "canceled"}:
                raise ValueError("prediction " + str(job.get("status")) + ": " + str(job.get("error", "no provider detail")))
            poll_url = job.get("urls", {}).get("get")
            if not poll_url:
                raise ValueError("provider did not return a prediction URL")
            deadline = time.monotonic() + self.timeout
            while time.monotonic() < deadline:
                poll = urllib.request.Request(poll_url, headers={"Authorization": f"Bearer {self.token}"})
                with urllib.request.urlopen(poll, timeout=60) as response:
                    job = json.loads(response.read().decode())
                if job.get("status") == "succeeded":
                    output = job.get("output")
                    url = output[-1] if isinstance(output, list) else output
                    parsed = urlparse(str(url))
                    if parsed.scheme != "https" or not parsed.hostname:
                        raise ValueError("provider returned an invalid video URL")
                    with urllib.request.urlopen(url, timeout=180) as response:
                        data = response.read()
                    if len(data) < 1024:
                        raise ValueError("provider returned an empty or invalid video")
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    destination.write_bytes(data)
                    return destination
                if job.get("status") in {"failed", "canceled"}:
                    raise ValueError("prediction " + str(job.get("status")) + ": " + str(job.get("error", "no provider detail")))
                time.sleep(3)
            raise TimeoutError("AI video prediction timed out")
        except Exception as error:
            if isinstance(error, PipelineError):
                raise
            raise PipelineError(f"AI video generation failed: {error}") from error
