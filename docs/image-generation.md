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

## Free Kaggle GPU worker

The worker is in `kaggle/yoddha-animal-scenes/`. It uses the public
[Stable Diffusion 1.5 model](https://huggingface.co/stable-diffusion-v1-5/stable-diffusion-v1-5)
with half precision on a Kaggle T4, generating at
512x768 and resizing scene stills to the dimensions expected by YODDHA.
Review and follow the model's CreativeML OpenRAIL-M license and use
restrictions before using the output.
Kaggle GPU availability depends on account eligibility, quota, and current
capacity; repository metadata does not establish that eligibility.

1. Create a private Kaggle dataset containing the exact `story.json` the
   pipeline should render. It must include `id`, `title`, `narration`, and a
   non-empty `scenes` list with a `description` for each scene. Keep the same
   file locally.
2. Create another private dataset containing `worker.py` from
   `kaggle/yoddha-animal-scenes/`.
3. Install the Kaggle CLI and push the notebook from the repository root:

   ```sh
   python -m pip install kaggle
   kaggle kernels push -p kaggle/yoddha-animal-scenes
   ```

4. In Kaggle, attach the datasets using the names `yoddha-story` and
   `yoddha-worker`, enable internet, select an available GPU accelerator, and
   run the notebook. If Kaggle denies GPU access or allocation, the worker
   stops with an explicit error.
5. Download notebook output and copy `character-reference.png`,
   `thumbnail.png`, and every `scene-NNN.png` into
   `artifacts/<story-id>/` next to the matching story JSON. The worker keeps
   completed scenes when rerun in the same Kaggle working session; Kaggle
   working storage may be cleared when a session ends.
6. Render locally without publishing:

   ```sh
   IMAGE_PROVIDER=kaggle KAGGLE_STORY_FILE=/path/to/story.json \
     python -m yoddha --production
   ```

   The story `id` must match the asset directory name. YODDHA retains its
   1080x1920 final render with narration, subtitles, audio mix, and thumbnail
   support. Existing `sd-webui` and explicitly enabled stock paths remain
   available.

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
