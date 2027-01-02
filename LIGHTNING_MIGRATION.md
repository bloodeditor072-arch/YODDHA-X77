# Lightning AI migration status

## Current verified state

The repository's Lightning workflow is a **read-only account preflight**. It
lists Teamspaces and verifies a configured Studio; it does not start a Studio,
allocate a GPU, submit a job, generate video, or publish.

The last recorded account check resolved organization `bloodeditor072-org` using
the configured `LIGHTNING_API_KEY`, but found no Teamspaces visible to that
identity. The Organization lookup demonstrates that the API key was accepted
for that request; it does not verify Teamspace access or compute eligibility.
No Teamspace or Studio name is currently verified. Do not substitute the
unverified names from PR #27 or assume `Yoddha X77` is accessible.

## Required repository configuration

Set these in **Settings → Secrets and variables → Actions**:

- Secret `LIGHTNING_API_KEY`: API key for the Lightning account to inspect.
- Variable `LIGHTNING_ORG`: exact organization slug, or empty for a personal
  Teamspace.
- Variable `LIGHTNING_TEAMSPACE`: exact Teamspace name visible to that account.
- Variable `LIGHTNING_STUDIO`: exact Studio name inside that Teamspace.

The current workflow uses API-key authentication and does not require a
`LIGHTNING_USER_ID` secret. Never put credentials in workflow YAML, variables,
source files, or logs.

Run **Lightning AI read-only preflight** only after the account owner confirms
the exact Teamspace and Studio names. A passing preflight verifies resource
visibility only; it does not prove that an AI video worker can run or that GPU
capacity is free.

## Safe migration gates

Before replacing Kaggle for production:

1. Confirm that the configured identity can see the intended Organization,
   Teamspace, and Studio with the read-only preflight.
2. In the Lightning account, verify the actual GPU type, free-credit/quota
   availability, regional capacity, storage, network/model download access,
   and pricing. No such availability or compatibility check has succeeded.
3. Confirm the Wan2.1 worker's memory, runtime, storage, and artifact-transfer
   requirements against that exact GPU and Studio. Do not start compute during
   this check.
4. Only after explicit approval for any required compute, implement and test a
   non-publishing single-scene run, verify its real video artifact, then validate
   a complete short before considering a provider switch.
5. Keep Kaggle and Lightning selection separate until the new path passes
   end-to-end validation. Never silently fall back to paid compute, still
   images, stock footage, or a synthetic preview.

No Lightning GPU job, video generation, YouTube upload, or migration from
Kaggle has been performed.
