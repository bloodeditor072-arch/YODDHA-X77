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
repository secrets. The workflow token needs repository Contents: Read and
write permission to push the operational `yoddha-state` branch; repository/org
policy or branch protection must allow that write. The workflow writes only
`history.json` and `uploads.json` to this dedicated branch, never to `main`.
Protect `main` and the state branch against unintended changes or deletion.
Provider secrets are injected only into the live-publishing step; the synthetic
dry-run step receives no provider secrets.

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
| `ENABLE_REAL_PUBLISHING` | unset/false | Required safety gate for both scheduled and manually requested publishing |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | OpenAI-compatible API base URL |
| `OPENAI_MODEL` | `gpt-4o-mini` | Chat-completions model |
| `ELEVENLABS_VOICE_ID` | empty | Voice ID to use with `eleven_multilingual_v2` |
| `YOUTUBE_PRIVACY_STATUS` | `public` | `public`, `unlisted`, or `private` |
| `TIKTOK_PRIVACY_LEVEL` | `SELF_ONLY` | Privacy level allowed for the authorized creator |

The Actions workflow runs daily at 02:15 UTC (08:00 Nepal time). Until
`ENABLE_REAL_PUBLISHING` is set to `true`, both scheduled runs and manual runs
use a synthetic dry run. After credentials, permissions, privacy settings, and
quotas have been verified and publishing is explicitly approved, set the
variable to `true`; scheduled runs then publish, and a manual run publishes only
when its `publish` input is selected. Publishing is additionally restricted to
the default branch (`main`). Scheduled workflows run only when the workflow file
exists on the repository's default branch. Real production calls may incur paid
usage; do not enable the publishing gate for tests.

`history.json` and `uploads.json` are committed to the dedicated `yoddha-state`
branch across runs. Runs are serialized, and the state commit runs even after a
production failure, so category rotation and upload checkpoints do not depend
on the evictable Actions cache. This branch is operational data, not a backup;
protect it from manual deletion and retain normal repository backups.

## API and content notes

- YouTube uploads use OAuth and resumable 8 MiB media chunks. The uploaded
  video's privacy status is read back and checked before the run succeeds.
- TikTok uploads use the Content Posting API file-upload/chunk protocol and
  poll the publish-status endpoint. The app and creator must be approved for
  the required scopes and privacy level. Automatic access-token refresh and
  rotation are not implemented; renew `TIKTOK_ACCESS_TOKEN` before expiry.
- ElevenLabs calls `POST /v1/text-to-speech/{voice_id}` using
  `eleven_multilingual_v2` and `mp3_44100_128`.
- Provider HTTP endpoints require HTTPS, except loopback URLs for local tests.
  Pexels scene downloads are restricted to `images.pexels.com`.
- OAuth credentials are written with owner-only permissions and removed after
  the workflow job. Live provider APIs and account authorization have not been
  exercised by the automated test suite.
- Pexels supplies stock imagery. The renderer synthesizes a gentle harmonic
  background score and transition chimes locally; no licensed music is bundled.
- The final video and sidecar SRT are kept as workflow artifacts for 14 days.
- Duplicate prevention compares normalized narration text, not semantic
  similarity. If a cross-platform publish is incomplete or cannot be verified,
  the workflow blocks new story generation to avoid accidental duplicates; an
  operator must resolve that upload state.
