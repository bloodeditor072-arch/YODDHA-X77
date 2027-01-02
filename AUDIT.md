# YODDHA X77 implementation checklist

> **Current status (2027-01-02):** This file preserves the initial implementation
> history; older test counts and operator checkboxes below are historical. The
> scheduled Actions run is preflight-only. GPU production requires manual
> `free_only=true`, and publishing separately requires manual `publish=true`.
> The latest observed production run stopped because `KAGGLE_KEY` was missing.
> Lightning authentication resolved the configured organization, but no
> Teamspace was visible. No GPU video or YouTube upload is verified.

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
- [x] Legacy TikTok upload code remains in the repository; TikTok is out of scope and is not part of the production workflow.
- [x] Scheduled Actions preflight and manually gated production workflow; scheduled jobs do not allocate GPU or publish.
- [x] CLI defaults to a synthetic dry run; live generation/publishing requires explicit flags.
- [x] Durable `yoddha-state` branch persistence, including state commits after failed production jobs.
- [x] `.gitignore` coverage for credentials, caches, generated media, and temporary outputs.
- [x] Tests for core behavior, provider failures, upload handling, rendering checks, and workflow safety.
- [x] Historical initial result: 54 tests passed; a synthetic FFmpeg dry run produced a 1080x1920 preview with video/audio streams. This is not AI video generation.

## Requires operator configuration

- [ ] Configure the repository secrets and variables listed in `docs/SETUP.md`.
- [ ] Configure Kaggle repository secrets `KAGGLE_USERNAME` and `KAGGLE_KEY`; the last observed production run reported only `KAGGLE_KEY` missing.
- [ ] Configure Lightning secret `LIGHTNING_API_KEY` and repository variables `LIGHTNING_ORG`, `LIGHTNING_TEAMSPACE`, and `LIGHTNING_STUDIO` with exact account-visible resources.
- [ ] Verify a free Kaggle T4 smoke report, then explicitly authorize a non-publishing real short production run.
- [ ] Verify YouTube OAuth and the intended channel, then separately authorize a real upload only after production validation.
- [ ] Do not enable paid GPU or paid APIs without separate explicit approval.

## Not claimed as complete

- The initial source had no existing implementations or tests to verify as working.
- Real external API calls, account authorization, and public posts have not been performed.
- Production output quality and provider-specific quota/approval limits require testing with the operator's accounts.
- Duplicate-story detection is exact normalized narration matching, not semantic similarity.
- An ambiguous or incomplete cross-platform upload blocks new story production until an operator resolves the persisted upload state.
