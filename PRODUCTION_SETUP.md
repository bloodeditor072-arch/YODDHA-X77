# YODDHA-X77 production setup

## What the scheduled workflow does

- Runs daily at **08:00 Nepal time / 11:15 Japan time** (02:15 UTC).
- Uses the local/offline Nepali story engine; it does not call a paid text-generation API.
- Uses the configured Kaggle notebook to generate Wan2.1 AI video scenes. The workflow requires valid Kaggle API credentials and available free GPU quota.
- Requires an 8–10 minute validated master video, then creates sequential 1–3 minute YouTube parts with separate titles, descriptions and thumbnails, plus a Short.
- The scheduled workflow is configured to publish to YouTube with **public** privacy. It does not fall back to Pexels, stock footage, still-image slideshows or repeated clips.
- A scheduled run can still fail if Kaggle quota, Kaggle credentials, YouTube OAuth credentials, YouTube API access, or media validation is unavailable. A successful CI test does not prove a real video was generated or uploaded.

## GitHub Actions repository secrets

Add these under **Settings → Secrets and variables → Actions → Repository secrets**:

Required for scheduled AI video production:
- `KAGGLE_USERNAME`: Kaggle account username.
- `KAGGLE_KEY`: Kaggle API token.

Required for scheduled public YouTube publishing:
- `YOUTUBE_CLIENT_SECRETS_JSON`: complete OAuth desktop-client JSON.
- `YOUTUBE_TOKEN_JSON`: complete authorized-user token JSON with YouTube upload scope.

Never paste tokens into source files, notebooks, commits, issues, or chat messages. Do not expose their values in workflow logs.

## One-time YouTube OAuth setup

1. In Google Cloud Console, create/select a project and enable **YouTube Data API v3**. Check the project's quota and API terms before use.
2. Configure the OAuth consent screen. While the app is in Testing, add the Google account that owns the YouTube channel as a test user.
3. Create an OAuth Client ID of type **Desktop app** and download its JSON file.
4. On a trusted computer, place it at `.credentials/client_secrets.json` inside the repository. The `.credentials/` directory is ignored by Git.
5. Install the project and authorize the account locally:

```bash
python -m pip install -e .
python -c "from pathlib import Path; from yoddha.youtube import build_youtube_service; build_youtube_service(Path('.credentials/client_secrets.json'), Path('.credentials/youtube-token.json'))"
```

6. Add the complete contents of the two local JSON files to the matching GitHub Actions secrets above. Never commit or send these files in chat.
7. The workflow verifies YouTube's returned privacy status after upload. The scheduled workflow requests **public**; manual workflow runs default to no publishing.

If Google's consent screen remains in Testing, refresh-token lifetime can be limited; re-authorize if Google later rejects the stored token. Do not enable public publishing merely to test OAuth.

## Kaggle requirements

The account must have Kaggle API access and available free NVIDIA GPU quota. The configured project resources are:

- Kernel: `sandysharma1/yoddha-x77-animal-scene-generator`
- Story dataset: `sandysharma1/yoddha-story`
- Worker dataset: `sandysharma1/yoddha-worker`

Before each GPU run, the pipeline versions both datasets from the current repository contents, then pushes the kernel. The kernel downloads Wan2.1 T2V 1.3B and generates the planned clips. An 8–10 minute narration normally needs about 96–120 individual five-second clips. This can take substantial time and is subject to Kaggle's free GPU quota and usage limits; no paid GPU or paid video API is configured in the scheduled workflow. If Kaggle asks for payment or an upgrade, stop rather than approve it.

## Manual workflow controls

- Manual workflow dispatch defaults to `publish=false` and `free_only=false`; it will not start GPU production or upload by default.
- Set `free_only=true` only when explicitly authorizing a free Kaggle GPU production run.
- Set `publish=true` only when explicitly authorizing a public YouTube upload for that manual run.
- The command-line tool does not publish unless `--publish` is passed.

## Safety and quality gates

- The production renderer rejects still images and short clips. It will not loop a five-second clip to fake a movie.
- The Kaggle output manifest must confirm all scenes completed, real video streams, motion scores and distinct scene files.
- The master narration must measure 480–600 seconds before final rendering. The pipeline splits the validated master into 3–4 sequential 1–3 minute YouTube parts.
- If generation, validation, upload or YouTube processing fails, the workflow should fail rather than report a successful publication.
- The episode splitter creates sequential excerpts from the validated master; it does not independently rewrite each episode into a separate story. Review the complete sequence for narrative continuity.
- Wan2.1 text-to-video cannot guarantee perfectly identical faces across 96–120 scenes. A visually reviewed GPU render is required before treating the movie as production-quality.
