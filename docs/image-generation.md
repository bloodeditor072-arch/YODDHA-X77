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

Stock moving footage remains available only as an explicit fallback by setting `IMAGE_FALLBACK=stock`. It is labeled in the run output and is not represented as AI-generated. Long-video and Shorts publishing settings are unaffected.

## Free Kaggle AI video worker

The worker in `kaggle/yoddha-animal-scenes/` generates actual moving video
with the open [Wan2.1 T2V 1.3B Diffusers model](https://huggingface.co/Wan-AI/Wan2.1-T2V-1.3B-Diffusers).
It uses half precision, Diffusers model CPU offload, VAE tiling/slicing when
available, and 480x832 output to fit a Kaggle NVIDIA T4. Each scene is encoded
as `scene-NNN.mp4` and checked with `ffprobe`; no still-image animation or
stock footage is involved. Review the model card and Apache 2.0 license before
use. Kaggle GPU availability depends on account eligibility, quota, and capacity.

1. Create a private Kaggle dataset containing the exact `story.json` the
   pipeline should render. It must include `id`, `title`, `narration`, and a
   non-empty `scenes` list with a `description` for each scene. Keep the same
   file locally.
2. Create another private dataset containing `worker.py` from
   `kaggle/yoddha-animal-scenes/`. Install the Kaggle CLI and push the notebook
   from the repository root:

   ```sh
   python -m pip install kaggle
   kaggle kernels push -p kaggle/yoddha-animal-scenes
   ```

4. Attach datasets as `yoddha-story` and `yoddha-worker`, enable internet, and
   select the NVIDIA Tesla T4 accelerator. The notebook defaults to
   `TEST_MODE=1`, generating just one 9-frame test clip. Inspect its logs and
   MP4 before changing the notebook environment to `TEST_MODE=0` for all story
   scenes. Every character prompt includes the registered face, fur, body,
   clothing, and accessories. Completed clips and fingerprints are tracked in
   `/kaggle/working/yoddha-output/manifest.json`; reruns validate and reuse
   matching MP4 files. Kaggle may clear working storage after a session.
5. Download notebook output with `kaggle kernels output
   sandysharma1/yoddha-animal-scenes -p kaggle-output`; inspect
   `scene-001.mp4` and `manifest.json`. No YouTube upload is performed by this
   worker.

To submit only the GPU test, first push the updated notebook (this command
submits the notebook definition; it does not start a full story render):

```sh
kaggle kernels push -p kaggle/yoddha-animal-scenes
kaggle kernels status sandysharma1/yoddha-animal-scenes
```

Then run the kernel in Kaggle with the two named datasets attached, internet
enabled, and the NVIDIA T4 selected. The notebook defaults to the one-scene
test. Download the result with the `kaggle kernels output` command above.
### Kaggle API credentials

Create an API token through your Kaggle account settings. Store it using
Kaggle's documented credential flow in `~/.kaggle/kaggle.json` (or the
supported `KAGGLE_USERNAME` and `KAGGLE_KEY` environment variables), set
owner-only file permissions, and keep it outside this repository. Never paste
the token into a notebook, issue, terminal transcript, or chat. Do not commit
credentials. Kaggle may require phone verification or other account checks
and may restrict GPU quota; those restrictions cannot be bypassed here.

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
still images; they are not reported as AI video. Wikimedia/Pexels footage
remains an explicitly configured stock route.
