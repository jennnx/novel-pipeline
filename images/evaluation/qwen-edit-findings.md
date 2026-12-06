# Qwen Edit correction experiment — retired

> Story-specific passages in this file were removed or replaced with bracketed placeholders.

## Decision

The 2026-07-16 Qwen Image Edit 2511 correction experiment is retired and is
not part of production inference.

- Route ordinary local image edits to GPT image editing.
- [One routing rule removed.]
- Do not use Qwen Edit as a final correction pass for [item removed], connected
  anatomy, hands, or [item removed].

## Blind result

The holdout contained 15 source failures, in two slices of seven and eight. Three
seeds were generated for each source. Each Qwen result was reviewed both as a
raw edit and as a locally masked composite, giving 90 blind candidates.

Strict success required all three answers to be yes: the requested correction
was right, everything else was preserved, and the image was shippable.

| Slice | Strict candidate success | Cases with at least one success |
|---|---:|---:|
| Slice 1 (seven sources) | 17/42 (40%) | 5/7 (71%) |
| Slice 2 (eight sources) | 0/48 (0%) | 0/8 (0%) |
| Raw Qwen output | 11/45 (24%) | — |
| Masked composite | 6/45 (13%) | — |

Simple local changes could work well: the training-sword correction succeeded
6/6 times, and the steam/expression correction succeeded 4/6 times. Complex
hands, multi-person contact, and [item removed] did not produce a
single strict success.

Prompt wording mattered heavily. Pronouns or short ownership phrases were not
enough. Literal prompts could still produce disconnected or floating hands,
and masking often prevented Qwen from changing enough connected anatomy.

## Operational result

All 60 paid edit jobs completed. Warm Qwen sampling had a median execution
time of 8.3 seconds. Nine model-family load/switch jobs had a median execution
time of 168.7 seconds. The shared worker was technically functional, but the
switch cost made alternating RedMix and Qwen unattractive.

## Preserved evidence

`BLIND_REVIEW.json` (not included) is Jay's completed anonymous review. Its review fingerprint
is `671c79740ae5eb21f3a5996384caba243c5df3e3d7ae4c8b45f478b999d2f26f`.

The generated candidates, masks, reports, client code, runner, tests, and
shared-worker Qwen support were removed after this decision.
