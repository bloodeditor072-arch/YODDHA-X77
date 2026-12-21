# YODDHA-X77 Blender character rig

This is an optional Blender-native 3D character asset builder. It creates a simple
anthropomorphic character mesh, a named armature, a looping walk cycle, and
audio-envelope-driven mouth movement from a 16-bit PCM WAV narration track.

Run locally after installing the free Blender application:

```bash
blender -b --python blender/yoddha_character.py -- \
  --identity artifacts/story.json \
  --audio artifacts/narration.wav \
  --output artifacts/blender \
  --preview
```

The output is a reusable `yoddha_character.blend` project and, with `--preview`,
an MP4 animation. The builder is an initial rig prototype; it is not yet wired
into the Wan2.1 scene pipeline, and its generic mesh does not yet reproduce each
registered animal's exact species-specific appearance. Inspect and approve it
before using it in a published movie.
