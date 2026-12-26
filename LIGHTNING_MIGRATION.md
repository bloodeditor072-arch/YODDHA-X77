# Lightning AI integration — safe migration

This feature branch prepares a read-only account preflight before replacing Kaggle.

Known account details:
- Organization: `bloodeditor072`
- Existing Studio name: `scratch-studio-devbox`
- Exact Teamspace name: must be supplied in the workflow input; it is not safely inferable from either value above.

Required GitHub Actions secrets:
- `LIGHTNING_API_KEY`
- `LIGHTNING_USER_ID` (the Lightning SDK Studio documentation requires both values for external SDK access)

Run the **Lightning AI read-only preflight** workflow on this branch with the exact Teamspace name. It only lists Studios and checks the existing Studio. It does not start/switch a Studio, allocate a GPU, submit a Job, or incur GPU charges.

The production workflow remains unchanged and continues to reference Kaggle until a later change implements and tests the Lightning worker, artifact transfer, and YouTube end-to-end path. Do not enable paid compute without explicit user approval.
