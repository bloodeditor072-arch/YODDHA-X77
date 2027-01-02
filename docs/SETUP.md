# Setup and safe operation

## Local checks

Install Python 3.11+ and FFmpeg. Then run:

```sh
python -m pip install -e ".[test]"
python -m pytest
python -m yoddha --dry-run
```

The dry run creates synthetic test assets only. It is not a production video and must never be uploaded as one.

## Production target

The workflow defaults to one 75–135 second vertical Nepali animal-story video. An optional manual `video_mode=long` creates an 8–10 minute master and sequential validated episode parts. The story engine runs offline, and genuine moving scenes must come from the Wan2.1 worker on Kaggle free GPU. Stock footage, Pexels/Commons downloads, still-image slideshows and repeated/frozen clips are not valid substitutes.

See [PRODUCTION_SETUP.md](../PRODUCTION_SETUP.md) for the manual production controls, Kaggle resources, required GitHub Actions secrets and public YouTube verification rules.

## GitHub Actions

The existing schedule runs preflight only; it never starts GPU production or publishes. GPU production and publishing are disabled by default and require separate manual input opt-ins.

Manual dispatch defaults to no production and no publishing. It requires `free_only=true` to use Kaggle GPU and `publish=true` to authorize public publishing for that manual run. `video_mode` defaults to `short`; select `long` only after the short path passes.

Required repository secrets:
- Either `KAGGLE_API_TOKEN` or both `KAGGLE_USERNAME` and `KAGGLE_KEY`
- `YOUTUBE_CLIENT_SECRETS_JSON`
- `YOUTUBE_TOKEN_JSON`

Set repository variable `YOUTUBE_CHANNEL_ID` to the exact intended channel ID;
the publish preflight fails before GPU work if the OAuth account does not match.

Never commit or paste secret values into source files, logs, issues or chat. Do not approve paid GPU or paid API usage without separate user approval.

For modern Kaggle auth, create an API token in [Kaggle API settings](https://www.kaggle.com/settings/api) and store it as the `KAGGLE_API_TOKEN` secret. Alternatively, store the `username` and `key` from a legacy `kaggle.json` as `KAGGLE_USERNAME` and `KAGGLE_KEY`. Kaggle CLI 2.2.6 is pinned in both workflows; when both formats are configured, the modern token is selected and legacy credentials are removed from the child process environment. Never commit or share `kaggle.json` or token values. The Kaggle account must have access to the configured private kernel and both input datasets. Before story generation, the workflow checks credentials and enforces the expected NVIDIA T4 kernel configuration; the pipeline repeats those checks before production output.

The separate Lightning AI check requires the `LIGHTNING_API_KEY` repository secret and repository variables `LIGHTNING_ORG` (exact organization slug, optional only for personal Teamspaces), `LIGHTNING_TEAMSPACE`, and `LIGHTNING_STUDIO` (exact accessible names). The check is read-only and does not start compute. The last recorded run found no Teamspaces visible to the configured API-key identity; verify account membership/access and set the exact names before expecting it to pass. See [PRODUCTION_SETUP.md](../PRODUCTION_SETUP.md) and [LIGHTNING_MIGRATION.md](../LIGHTNING_MIGRATION.md) for the complete setup and migration gates.

For a safe Kaggle test, first run the manual **Kaggle free-GPU smoke test** workflow with `run_gpu_smoke_test=true`; it tests only CUDA/FFmpeg and cannot publish. After its report passes, use the production workflow with `free_only=true`, `video_mode=short`, and `publish=false` for a full generated-video validation without YouTube upload. The smoke test is gated off by default and does not fall back to paid compute.

## Persistent state and artifacts

The `yoddha-state` branch stores upload checkpoints and story history so retries can avoid duplicate uploads. It is operational state, not a backup. The production workflow uploads generated artifacts for 14 days.

A passing CI run only confirms code/tests. Production is complete only after the Kaggle output is validated, YouTube returns a video ID, and the channel's public video list confirms publication.

When publishing is explicitly enabled, the pipeline validates the authorized-user refresh token and checks read-only access to the authenticated YouTube channel before story or GPU work. Interactive OAuth is disabled in GitHub Actions, so missing or expired authorization stops the run rather than prompting for a browser login or attempting an upload.
