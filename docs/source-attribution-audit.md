<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->

# Source Attribution Audit

Updated: 2026-12-29

This is the maintained classification record for Nova Avatar source roots. It
does not relicense code, models, weights, voices, datasets, or services. The
root [LICENSE](../LICENSE), [NOTICE](../NOTICE), and
[THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) remain controlling where
applicable.

## Classification

| Source root | Classification | Required treatment | Current action |
| --- | --- | --- | --- |
| `src/server/`, `src/config/`, `src/llm/`, `src/tts/`, `src/vad/`, `src/asr/`, `web/`, `scripts/` | Inherited and substantially modified Nova Avatar application code | Retain applicable Linly-Talker-Stream / LiveTalking attribution and an explicit modification notice. | Audit headers individually before changing them; do not bulk replace. |
| `src/avatars/musetalk/` | MuseTalk-derived integration plus Nova Avatar orchestration | Retain Tencent Music Entertainment Group copyright and MIT attribution for derived code. Models and dependencies need their own review. | Local MuseTalk license copy is retained. Individual-file origin review remains open. |
| `src/avatars/wav2lip/` *(removed 2026-12-07)* | Removed Wav2Lip-derived integration (historical revisions only) | Retain upstream restriction and label **Research / Non-commercial** in notices. | Removed from branch; notice kept under `third_party/licenses/`. |
| `src/avatars/ernerf/`, `src/avatars/talkinggaussian/`, `src/avatars/ultralight/` *(removed 2026-12-07)* | Removed optional engines and vendor trees (historical revisions only) | Preserve embedded notices in historical revisions; verify independently before reuse. | Removed from branch. |
| `src/vision/gtr/` | Vendored MIT LibreYOLO / GTR inference subset | Retain `LICENSE`, `NOTICE`, and `LICENSE-APACHE.md` (Depth-Anything-V2, D-FINE, RT-DETR, DETR, RF-DETR derived notices). | Notices retained alongside source. |
| `third_party/licenses/` | Third-party license notices | Keep without rebranding. | Contains MuseTalk MIT, Wav2Lip non-commercial, `pypdfium2-5.14.0/`, and `tesseract/` notices. |
| `src/scene/`, `src/knowledge/`, `src/weather/`, `src/vision/proximity.py` | Nova Avatar-authored integration code | Nova Avatar Apache-2.0 SPDX header; runtime dependencies (Haystack, Qdrant, `pypdfium2`, `pypdf`, `python-docx`) are recorded in `THIRD_PARTY_NOTICES.md`. | Files carry the Nova Avatar header. |
| `docs/`, `tests/` and new Nova Avatar-only files | Nova Avatar-authored unless a file identifies another source | Use the Nova Avatar Apache-2.0 SPDX header only after confirming no copied third-party source. | New audit, workflow, stack, and profile files use Nova Avatar attribution. |

## Evidence and boundaries

- `NOTICE` retains Kedreamix, Linly-Talker-Stream, and LiveTalking attribution.
- `THIRD_PARTY_NOTICES.md` records the MuseTalk MIT boundary and Wav2Lip's
  non-commercial restriction.
- Wav2Lip has been removed from the runtime catalog and settings UI (2026-12-07); `THIRD_PARTY_NOTICES.md` and `third_party/licenses/Wav2Lip-NON-COMMERCIAL-NOTICE.txt` retain the non-commercial boundary.
- `config/config_commercial.yaml` uses MuseTalk, not Wav2Lip. It is a
  deployment starting point, not an entitlement to distribute any artifact.

## Follow-up source work

Do not add identical headers across vendor trees. For each source file changed
in future work, first classify it as inherited/modified, Nova Avatar-authored,
MuseTalk-derived, Wav2Lip-derived, or other third-party/generated code. Then
retain or add the source-specific notice required by that classification.

The remaining per-file provenance review is intentionally tracked as ongoing
maintenance, not represented as complete by this root-level audit.
