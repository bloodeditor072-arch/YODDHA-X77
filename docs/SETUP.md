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

The current workflow is short mode: one 75–135 second vertical Nepali animal-story video. The story engine runs offline, and genuine moving scenes must come from the Wan2.1 worker on Kaggle free GPU. Stock footage, Pexels/Commons downloads, still-image slideshows and repeated/frozen clips are not valid substitutes.

See [PRODUCTION_SETUP.md](../PRODUCTION_SETUP.md) for the current schedule, Kaggle resources, required GitHub Actions secrets and public YouTube verification rules.

## GitHub Actions

The production workflow is scheduled for 02:15 UTC (08:00 Nepal / 11:15 Japan). Scheduled publishing is configured for public YouTube upload after successful AI generation and validation.

Manual dispatch defaults to no production and no publishing. It requires `free_only=true` to use Kaggle GPU and `publish=true` to authorize public publishing for that manual run.

Required repository secrets:
- `KAGGLE_USERNAME`
- `KAGGLE_KEY`
- `YOUTUBE_CLIENT_SECRETS_JSON`
- `YOUTUBE_TOKEN_JSON`

Never commit or paste secret values into source files, logs, issues or chat. Do not approve paid GPU or paid API usage without separate user approval.

## Persistent state and artifacts

The `yoddha-state` branch stores upload checkpoints and story history so retries can avoid duplicate uploads. It is operational state, not a backup. The production workflow uploads generated artifacts for 14 days.

A passing CI run only confirms code/tests. Production is complete only after the Kaggle output is validated, YouTube returns a video ID, and the channel's public video list confirms publication.
