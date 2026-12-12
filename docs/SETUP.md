# Setup

## Local safe test

Install Python 3.11+, FFmpeg with libass, and a Devanagari font such as Noto Sans
Devanagari. Then install and run the test suite:

```sh
python -m pip install -e ".[test]"
python -m pytest
python -m yoddha
python -m yoddha --dry-run
```

The CLI defaults to a synthetic dry run; `--dry-run` makes that choice explicit.
Neither command calls production providers or publishes. `--production` invokes
paid generation providers but does not publish; `--publish` also uploads to
YouTube and TikTok. Do not use either live mode for testing.

## GitHub Actions configuration

After merging the workflow to the repository's default branch, add these
repository secrets:

| Secret | Purpose |
| --- | --- |
| `OPENAI_API_KEY` | Nepali story generation through the OpenAI-compatible endpoint |
| `PEXELS_API_KEY` | Search and download scene images |
| `ELEVENLABS_API_KEY` | Nepali voice synthesis |
| `TIKTOK_ACCESS_TOKEN` | TikTok Content Posting API access token with publishing scope |
| `YOUTUBE_CLIENT_SECRETS_JSON` | OAuth client JSON for the YouTube Data API |
| `YOUTUBE_TOKEN_JSON` | Authorized YouTube OAuth token JSON with refresh token |

Optional repository variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | OpenAI-compatible API base URL |
| `OPENAI_MODEL` | `gpt-4o-mini` | Chat-completions model |
| `ELEVENLABS_VOICE_ID` | empty | Voice ID to use with `eleven_multilingual_v2` |
| `YOUTUBE_PRIVACY_STATUS` | `public` | `public`, `unlisted`, or `private` |
| `TIKTOK_PRIVACY_LEVEL` | `SELF_ONLY` | Privacy level allowed for the authorized creator |

The Actions workflow runs daily at 02:15 UTC (08:00 Nepal time). Scheduled runs
publish; manual runs default to a synthetic dry run. Selecting `publish` for a
manual run invokes real providers and publishing APIs and may incur paid usage.
Do not enable that option until all credentials, account permissions, privacy
settings, and quotas have been verified.

`history.json` and `uploads.json` are stored in the GitHub Actions cache across
runs. Workflow concurrency is serialized and each run saves its updated cache
even after a failure. GitHub may evict caches, so this is not an archival
guarantee; restore the state files from a retained workflow artifact/backup if
long-term state retention is required.

## API and content notes

- YouTube uploads use OAuth and resumable 8 MiB media chunks. The uploaded
  video's privacy status is read back and checked before the run succeeds.
- TikTok uploads use the Content Posting API file-upload/chunk protocol and
  poll the publish-status endpoint. The app and creator must be approved for
  the required scopes and privacy level.
- ElevenLabs calls `POST /v1/text-to-speech/{voice_id}` using
  `eleven_multilingual_v2` and `mp3_44100_128`.
- Pexels supplies stock imagery. FFmpeg synthesizes a simple background tone
  and transition sound effects locally; no licensed music is bundled.
- The final video and sidecar SRT are kept as workflow artifacts for 14 days.
