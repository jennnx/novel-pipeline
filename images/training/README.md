# Character A v1 — Krea 2 LoRA training workspace

This persistent workspace is pinned to Musubi Tuner v0.3.4 at commit
`30c658c4f4b0bf05038b3346eff9670259b10fc7`. It trains against the official
Krea 2 Raw BF16 model. It does not download or use Krea Turbo.

## Final handoff

Put the approved flat image/caption pairs in `images/`. Every image needs a
same-stem UTF-8 `.txt` caption containing the trigger `character-a character`.

```bash
cd /workspace/lora-training/character-a/v1
./scripts/status.sh
./scripts/cache.sh
./scripts/dryrun.sh
./scripts/train.sh --yes
```

`cache.sh --reset` intentionally clears only Character A v1's Musubi cache before
rebuilding it. Use that after changing the frozen dataset.

If training is interrupted:

```bash
./scripts/resume.sh --yes
```

After the full run exits successfully, finalize the immutable training record:

```bash
./scripts/finalize.sh --yes
```

`finalize.sh` refuses an active or incomplete run. It rechecks the frozen
121-pair dataset, caches, manifests, logs, all five retained checkpoints, and
the generic trainer-final file. It then hard-links only the numbered steps
800, 1000, 1200, 1400, and 1600 into
`/workspace/models/loras/character-a-v1/`. The distinct generic final stays only
in the training archive. Re-running the script is safe when the existing model
files are already the correct hard links.

The full run saves every 200 steps. `save_last_n_steps=800` is a step span, so
the final retained comparison weights are 800, 1000, 1200, 1400, and 1600.
During a run, `save_last_n_steps_state=1` keeps only the newest recovery state.
After a clean finish, only the final `character-a-v1-state` recovery state remains.

## Fixed settings

- dataset resolution: `[1024, 1024]` with aspect-ratio buckets
- batch size 1, gradient accumulation 1
- Raw BF16, SDPA; no FP8, block swapping, or gradient checkpointing
- AdamW, learning rate `1e-4`, constant scheduler
- rank/alpha 32/32
- `krea2_shift`, weighting `none`
- 1,600 steps, save every 200

Training and caching refuse to run if preflight fails. Training also refuses if
less than 85 GB of VRAM is free, which prevents an accidental collision with a
loaded ComfyUI model.
