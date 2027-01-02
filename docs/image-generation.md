# Local image generation

YODDHA can generate a reusable character reference, a separate image for every story scene, and a 1280x720 thumbnail through the AUTOMATIC1111 Stable Diffusion WebUI API. Images are generated locally; this repository does not bundle or download a model.

## Requirements

Install a compatible Stable Diffusion checkpoint in your local WebUI and launch it with `--api`. Set:

```dotenv
IMAGE_PROVIDER=sd-webui
IMAGE_API_URL=http://127.0.0.1:7860
IMAGE_FALLBACK=none
```

The pipeline checks `/sdapi/v1/sd-models` before generation and fails clearly if WebUI is unavailable or has no checkpoint. A GPU with sufficient VRAM is recommended; generation can run more slowly on CPU. The default scene output is 768x1024 and the thumbnail is 1280x720. Scene images use the generated character reference through img2img to help preserve identity.

Still images from this local image generator are not accepted as production video scenes. Production rendering requires AI-generated moving video; `IMAGE_FALLBACK=stock` is rejected, and no stock footage may substitute for failed AI video generation.

## Free Kaggle AI video worker

The worker in `kaggle/yoddha-animal-scenes/` generates actual moving video
with the open [Wan2.1 T2V 1.3B Diffusers model](https://huggingface.co/Wan-AI/Wan2.1-T2V-1.3B-Diffusers).
It uses half precision, Diffusers model CPU offload, VAE tiling/slicing when
available, and 480x832 output to fit a Kaggle NVIDIA T4. Each scene is encoded
as `scene-NNN.mp4` and checked with `ffprobe`; no still-image animation or
stock footage is involved. Review the model card and Apache 2.0 license before
use. Kaggle GPU availability depends on account eligibility, quota, and capacity.

1. The production workflow updates the configured private `yoddha-story` and
   `yoddha-worker` datasets from the current story and worker before submitting
   the production notebook. It validates the expected dataset IDs and NVIDIA
   T4 configuration; do not replace those resources with new ones unless the
   repository metadata and secrets are deliberately reconfigured.
2. The Kaggle account must be eligible for the free T4 quota and have access to
   the configured kernel and both datasets. Configure the legacy credentials
   as documented in [Production setup](../PRODUCTION_SETUP.md#configure-kaggle-authentication-securely).
   A repository preflight only checks that credential values are present and
   that local metadata is correct; it does not authenticate to Kaggle.
3. The dedicated **Kaggle free-GPU smoke test** Actions workflow is the
   recommended first remote check. It is manually gated, uses a separate
   NVIDIA-T4 script kernel, checks CUDA and FFmpeg, and does not publish or
   generate a story video. A passing report confirms only that this small
   kernel ran; it does not verify Wan2.1 model download, memory fit, scene
   generation, narration, or the final MP4.
4. After the smoke test passes and a free-GPU production run is explicitly
   authorized, use the production workflow with `free_only=true`,
   `video_mode=short`, and `publish=false`. This is the actual Wan2.1 pipeline
   check and consumes substantially more Kaggle GPU time. Review the generated
   scene MP4s and final validation artifact before separately authorizing any
   publishing.
5. Do not directly push the production kernel as a “smoke test”: its notebook
   sets `TEST_MODE=0` and can start generation for every planned scene.
   Production failures must stop the run; do not replace failed AI scenes with
   stock footage, still-image slideshows, or synthetic previews.

For a manually maintained Kaggle environment, the CLI command below pushes the
configured kernel and may start GPU execution; use it only after explicitly
authorizing a production run:

   ```sh
   python -m pip install kaggle
   kaggle kernels push -p kaggle/yoddha-animal-scenes
   ```

For completed production runs, generated clips and fingerprints are tracked in
`/kaggle/working/yoddha-output/manifest.json`; the worker validates matching
MP4s before reuse. Kaggle may clear working storage after a session.

For securely configuring the `KAGGLE_USERNAME` and `KAGGLE_KEY` GitHub Actions
secrets, see [Production setup](../PRODUCTION_SETUP.md#configure-kaggle-authentication-securely).
### Kaggle API credentials

This repository expects Kaggle's legacy credential pair:
`KAGGLE_USERNAME` and `KAGGLE_KEY`. In [Kaggle API settings](https://www.kaggle.com/settings/api),
under **Legacy API Credentials**, choose **Create Legacy API Key**; the downloaded
`kaggle.json` contains the two values. For local use, keep that file at
`~/.kaggle/kaggle.json` with owner-only permissions and outside the repository.
For GitHub Actions, store its `username` and `key` values in repository secrets
with the matching names. Never paste the file or token into a notebook, issue,
terminal transcript, or chat. See [Production setup](../PRODUCTION_SETUP.md#configure-kaggle-authentication-securely)
for the Actions steps. The newer `KAGGLE_API_TOKEN` flow is not currently wired
into this repository's preflight or provider.

Kaggle may require account verification and may restrict GPU quota; those
restrictions cannot be bypassed here.

The notebook requests a T4, GPU access, and internet. Kaggle may reject the
request, assign other hardware, restrict internet, or deny model downloads.
No Kaggle GPU execution is claimed unless the notebook actually completes a
CUDA generation run.

## AI moving video

The Kaggle worker above is the free/open model route. The optional existing
Replicate route below uses a paid external API:

```dotenv
VIDEO_PROVIDER=replicate
VIDEO_API_TOKEN=your-token
VIDEO_MODEL_VERSION=provider-model-version-id
VIDEO_API_URL=https://api.replicate.com/v1
```

The pipeline submits each detailed, identity-preserving scene prompt, waits for
its prediction to finish, downloads the returned video, and validates it during
rendering. A provider error, timeout, missing token, or missing model version
stops the run with a clear error. Availability, cost, quota, duration, and
output format depend on the selected Replicate model. The live paid API has not
been exercised in this environment. SD-WebUI and imported Kaggle PNGs remain
still images; they are not reported as AI video. Pexels/Wikimedia helpers are
not valid production scene providers and must never be used as substitutes.
