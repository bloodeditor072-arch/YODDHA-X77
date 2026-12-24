# YODDHA-X77 production setup

The pipeline uses the free Kaggle T4 GPU for Wan2.1 scene generation and Edge TTS for Nepali narration. It does not require Pexels or paid AI APIs for the scheduled story path; the offline Nepali story engine is used.

## GitHub repository secrets

Add these under **Settings → Secrets and variables → Actions → Repository secrets**:

- `KAGGLE_USERNAME`: Kaggle account username.
- `KAGGLE_KEY`: Kaggle API token.

Optional:
- `OPENAI_API_KEY`: only if using an OpenAI-compatible story-generation endpoint.
- `YOUTUBE_CLIENT_SECRETS_JSON` and `YOUTUBE_TOKEN_JSON`: only for private YouTube upload after OAuth authorization.

Optional repository variables:
- `OPENAI_BASE_URL`, `OPENAI_MODEL` (the scheduled workflow uses the offline Nepali story engine and does not need a paid text-generation API).

Do not paste API tokens into source files, notebooks, commits, or chat messages.


## One-time YouTube OAuth setup (Mac)

1. In Google Cloud Console, create/select a project and enable **YouTube Data API v3**.
2. Configure the OAuth consent screen. While the app is in Testing, add the Google account that owns the YouTube channel as a test user.
3. Create an OAuth Client ID of type **Desktop app** and download its JSON file.
4. In the repository folder on your Mac, run `mkdir -p .credentials`, then save that download as `.credentials/client_secrets.json`. The `.credentials/` directory is ignored by Git.
5. Install the project and run this command from the repository folder. It opens Google's consent page in your browser and writes a local token with upload/read-only scopes:

```bash
python -m pip install -e .
python -c "from pathlib import Path; from yoddha.youtube import build_youtube_service; build_youtube_service(Path('.credentials/client_secrets.json'), Path('.credentials/youtube-token.json'))"
```

6. In GitHub **Settings → Secrets and variables → Actions**, create repository secrets named `YOUTUBE_CLIENT_SECRETS_JSON` and `YOUTUBE_TOKEN_JSON`. Copy the complete contents of the two local JSON files into their matching secret fields. Never commit or send these files in chat.
7. Keep `ENABLE_REAL_PUBLISHING` unset/false until the finished movie has been watched and approved. The upload code verifies that YouTube reports the requested `private` privacy status.

If Google's consent screen remains in Testing, refresh-token lifetime can be limited; re-authorize if Google later rejects the stored token. Do not enable public publishing just to test OAuth.

## Kaggle requirements

The account must have Kaggle API access and an available NVIDIA T4 GPU quota. The project kernel is configured as:

- Kernel: `sandysharma1/yoddha-x77-animal-scene-generator`
- Story dataset: `sandysharma1/yoddha-story`
- Worker dataset: `sandysharma1/yoddha-worker`

Before each GPU run, the pipeline versions both datasets from the current repository contents, then pushes the kernel. The kernel downloads Wan2.1 T2V 1.3B and generates all planned clips. A complete 8–10 minute narration normally needs about 96–120 individual 5-second clips; GPU time and Kaggle quota can therefore be substantial.

## Safe production behavior

- Scheduled/manual production creates a video but does not upload unless the publishing gate is explicitly enabled.
- Manual publishing additionally requires the workflow input `publish=true`.
- The scheduled GitHub Actions workflow sets YouTube privacy to `public` and runs daily at 08:00 Nepal time (11:15 Japan time).
- Manual workflow runs default to no publish and no GPU job; the `free_only` input explicitly authorizes free Kaggle GPU production, and `publish` separately authorizes public YouTube uploads.
- The command-line tool does not publish unless `--publish` is passed.
- The production renderer rejects still images and short video clips. It never loops a 5-second clip to fake a movie.
- The master narration must measure 480–600 seconds before GPU generation begins. The pipeline then splits the validated master into 3–4 sequential 1–3 minute YouTube episode parts, each with a distinct title, description context, and thumbnail, plus one Short.

## Important quality limitation

Wan2.1 T2V uses a stable character description and seed for each shot, but text-to-video alone cannot guarantee perfectly identical faces across 96–120 scenes. A visually verified GPU render is required. If character identity drifts, the next upgrade is a reference-conditioned image-to-video workflow or a trained character LoRA; do not mark the movie production-ready until that review passes.
