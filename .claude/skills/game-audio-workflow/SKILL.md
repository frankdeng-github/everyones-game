---
name: game-audio-workflow
description: Scan audio gaps, generate SFX candidates, review takes in audio workspace cards, and verify engine integration.
---

# Game Audio Workflow

Manage sound effect and ambience production with strict `candidate` -> `review` -> `accepted` -> `integrated` tracking.

## Workflow
1. **Gap Discovery**:
   - Check audio backend health with `audio_get_status`.
   - Scan missing cues via `audio_scan_gaps` and inspect catalog entries with `eg_get_catalog`.
2. **Candidate Generation**:
   - Generate SFX takes using `audio_generate_sfx` (or import CC0 audio via `cc0_search_assets` + `cc0_import_asset`).
   - Record every generated take in an `audio` template card via `workspace_upsert_card` with `expected_etag`.
   - Never overwrite an existing take in place; append new takes and mark superseded ones `rejected` with `review_note`.
3. **Integration & Verification**:
   - Reimport audio assets with `godot_reimport_assets`.
   - Verify playback and zero runtime errors via `godot_get_runtime_errors` and `eg_run_verify`.
   - Run `workspace_verify_delivery` to confirm integrity and approval state before marking `accepted`.
