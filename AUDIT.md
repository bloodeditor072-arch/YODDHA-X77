# YODDHA X77 implementation checklist

The initial repository contained only `README.md`; no application, workflow,
tests, or configuration existed. This checklist describes the state added on
the production-pipeline branch.

## Initial audit: broken or missing at baseline

- [x] Scheduled and manual publishing were unavailable; there was no Actions workflow.
- [x] Nepali story generation, category rotation, tokenizer, voice, imagery, audio, subtitles, rendering, and validation did not exist.
- [x] YouTube/TikTok upload, retry, duplicate-prevention, and status-checking code did not exist.
- [x] No persistent history/upload state, test suite, dependency manifest, or `.gitignore` existed.
- [x] No existing implementation was available to patch or behavior that could be truthfully reported as working.

## Implemented in code and locally/mock tested

The checklist below means the implementation and its automated contract tests
exist. It does not imply live API verification or successful account publishing.

- [x] Python CLI and modular production pipeline.
- [x] Nepali story generation through a configurable OpenAI-compatible chat-completions endpoint.
- [x] Category rotation backed by atomic `history.json` persistence.
- [x] Pexels portrait-scene image retrieval with response validation.
- [x] ElevenLabs multilingual Nepali text-to-speech integration and API error reporting.
- [x] UTF-8 Devanagari-aware tokenization and timed Nepali SRT subtitle generation.
- [x] Portrait FFmpeg rendering, generated background music and transition effects, and ffprobe output validation.
- [x] YouTube resumable file upload, bounded retries, duplicate-state checks, and privacy-status readback.
- [x] TikTok chunked file upload, persistent publish IDs, duplicate-state checks, and publish-status polling.
- [x] Daily scheduled Actions workflow; manual runs default to a synthetic, no-publish dry run.
- [x] CLI defaults to a synthetic dry run; live generation/publishing requires explicit flags.
- [x] Durable `yoddha-state` branch persistence, including state commits after failed production jobs.
- [x] `.gitignore` coverage for credentials, caches, generated media, and temporary outputs.
- [x] Tests for core behavior, provider failures, upload handling, rendering checks, and workflow safety.
- [x] Test suite result: 54 passed; a synthetic FFmpeg dry run produced a validated 1080x1920 MP4 with video/audio streams.

## Requires operator configuration

- [ ] Configure the repository secrets and variables listed in `docs/SETUP.md`.
- [ ] Merge this working branch to the default branch only after approval; scheduled Actions do not run from this branch.
- [ ] Keep `ENABLE_REAL_PUBLISHING` unset/false until credentials, permissions, and dry-run output have been reviewed and live publishing is explicitly approved.
- [ ] Obtain/approve the required YouTube and TikTok API access and authorize the target accounts.
- [ ] Confirm channel/account privacy settings, publishing eligibility, and generated content before public rollout.
- [ ] Renew the TikTok access-token secret before expiry; automatic refresh/rotation is not implemented.

## Not claimed as complete

- The initial source had no existing implementations or tests to verify as working.
- Real external API calls, account authorization, and public posts have not been performed.
- Production output quality and provider-specific quota/approval limits require testing with the operator's accounts.
- Duplicate-story detection is exact normalized narration matching, not semantic similarity.
- An ambiguous or incomplete cross-platform upload blocks new story production until an operator resolves the persisted upload state.
