# ChatGPT Operations for YODDHA-X77

This document defines the work ChatGPT can perform in the connected repository and the work that must remain with the production services.

## ChatGPT can handle directly
When the user asks to continue the project, ChatGPT may use the connected GitHub tools to:
- inspect the current branch, pull request, source files, workflow runs, test results, and artifacts;
- review and edit Python, YAML, documentation, prompts, and tests on the existing working branch;
- write and quality-check original Nepali stories, narration, scene beats, titles, descriptions, hashtags, and thumbnail concepts;
- inspect render/publish failures and prepare focused fixes;
- verify that generated metadata is story-specific and that the expected output files are present;
- report completed work, blockers, exact next steps, and links to commits/PRs.

ChatGPT must preserve existing work, use small reviewable commits, and never silently merge a pull request or publish publicly.

## Phone-independent operation
The production workflow must run on GitHub Actions cloud runners, not on the user's phone or an open ChatGPT session. Once the workflow is correctly merged to the repository's default branch, enabled, and supplied with its required secrets, the scheduled run should start at 08:00 Japan time (the current cron is 23:00 UTC). The phone may be locked, powered off, disconnected, or the ChatGPT app may be closed; none of those should stop an already-running GitHub Actions job. A run can still fail or be delayed by GitHub Actions availability, quota/concurrency limits, missing credentials, or external provider failures. ChatGPT cannot continue making new code changes in the background after the chat is closed; those changes must be committed before the cloud workflow can execute them.

## Work that requires external execution or authorization
- Full 3D animation rendering requires the configured GPU/video provider and its credentials.
- YouTube upload requires valid YouTube OAuth credentials and the YouTube API.
- Scheduled 08:00 Japan-time production requires the workflow to be on the default branch, enabled GitHub Actions, valid secrets, and a successful production run.
- Public publishing requires the user's explicit authorization for the publishing action. A preference for public privacy is not by itself approval to merge code or start a public upload.
- Paid services or paid API usage require separate user approval.

## Default production safeguards
- TikTok is out of scope unless the user explicitly asks to add it again.
- Prefer free/local/openly licensed assets where practical; retain required attribution.
- Never expose, print, commit, or ask the user to paste secret values into chat. Ask the user to configure secrets in GitHub Settings instead.
- Do not claim a render, test, upload, schedule, or publication succeeded until the corresponding GitHub/YouTube result confirms it.
- Keep YouTube upload private for validation runs. Change to public only for an explicitly approved production release.
- Validate the long video duration (8–10 minutes), the short video format (vertical, at most 55 seconds), audio presence, non-empty story-specific metadata, and the existence of the long-video thumbnail before considering a production package ready.

## Continue-work checklist
1. Read the latest PR head and default-branch state.
2. Inspect the latest CI/workflow runs and artifacts.
3. Fix the highest-impact confirmed defect on the existing branch.
4. Add or update focused tests.
5. Re-run CI and inspect its actual result.
6. Report what is verified and what still needs credentials, user action, or approval.
