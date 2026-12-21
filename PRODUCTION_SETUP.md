# YODDHA-X77 production setup

The long-form pipeline is designed to use the free Kaggle T4 GPU for Wan2.1 scene generation and Edge TTS for Nepali narration. It does not require Pexels for the animated-video path. An OpenAI-compatible key is optional; without it the local Nepali story generator is used.

## GitHub repository secrets

Add these under **Settings → Secrets and variables → Actions → Repository secrets**:

- `KAGGLE_USERNAME`: Kaggle account username.
- `KAGGLE_KEY`: Kaggle API token.

Optional:
- `OPENAI_API_KEY`: only if using an OpenAI-compatible story-generation endpoint.
- `YOUTUBE_CLIENT_SECRETS_JSON` and `YOUTUBE_TOKEN_JSON`: only for private YouTube upload after OAuth authorization.
- `TIKTOK_ACCESS_TOKEN`: only after the TikTok app and Content Posting permissions are approved.

Optional repository variables:
- `OPENAI_BASE_URL`, `OPENAI_MODEL`, `ELEVENLABS_VOICE_ID`.
- `TIKTOK_PRIVACY_LEVEL` should remain `SELF_ONLY` for initial tests.
- `ENABLE_REAL_PUBLISHING` must remain unset or `false` until the complete movie has been reviewed.

Do not paste API tokens into source files, notebooks, commits, or chat messages.

## Kaggle requirements

The account must have Kaggle API access and an available NVIDIA T4 GPU quota. The project kernel is configured as:

- Kernel: `sandysharma1/yoddha-x77-animal-scene-generator`
- Story dataset: `sandysharma1/yoddha-story`
- Worker dataset: `sandysharma1/yoddha-worker`

Before each GPU run, the pipeline versions both datasets from the current repository contents, then pushes the kernel. The kernel downloads Wan2.1 T2V 1.3B and generates all planned clips. A complete 8–10 minute narration normally needs about 96–120 individual 5-second clips; GPU time and Kaggle quota can therefore be substantial.

## Safe production behavior

- Scheduled/manual production creates a video but does not upload unless the publishing gate is explicitly enabled.
- Manual publishing additionally requires the workflow input `publish=true`.
- YouTube defaults to `private`; TikTok defaults to `SELF_ONLY`.
- The command-line tool does not publish unless `--publish` is passed.
- The production renderer rejects still images and short video clips. It never loops a 5-second clip to fake an 8–10 minute movie.
- The narration audio must measure 480–600 seconds before GPU generation begins.

## Important quality limitation

Wan2.1 T2V uses a stable character description and seed for each shot, but text-to-video alone cannot guarantee perfectly identical faces across 96–120 scenes. A visually verified GPU render is required. If character identity drifts, the next upgrade is a reference-conditioned image-to-video workflow or a trained character LoRA; do not mark the movie production-ready until that review passes.
