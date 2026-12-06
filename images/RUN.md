# Run an image

> Story-specific passages in this file were removed or replaced with bracketed placeholders.

## Purpose

Submit a job to the Pod, get the PNG, and recover from common problems.

## Process

Need a live Pod in the local `.env`:

```text
POD_SSH_HOST=...
POD_SSH_PORT=...
POD_SSH_USER=root
POD_SSH_KEY=~/.ssh/id_ed25519
```

Most sessions will start with Jay giving you a `SSH` address for the specific pod he wants you to use.

If Jay does NOT give you a ssh/machine, use the Runpod API to see which Pods are available.
Try starting each one and see if you can get one started with a GPU.
If one starts, connect and see if a GPU/CUDA are available. If not, shut it off.

Note that it may take ~3 minutes for ComfyUI to load once started.

If ALL pods do not react/start up, STOP and tell the user. This happens more often than you think, as GPU availability is sparse.

Lastly, if YOU were the one that started the pod, or Jay explicitly told you to turn it off, please STOP the pod when you are done with your workflow. Every minute it stays on bills the user.

Note that the persistent volume for the pod lives on a shared `/workspace`, and all other data is erased on disconnect.

### The Model

There are two base checkpoints for image generations we use.

We have two models: Moody and Cutie. Those are both Krea 2-based models.

Moody is the default checkpoint.
[Rule for which content goes to Moody removed.]

Cutie Mix V4 is the override. [Rule for which content goes to Cutie removed.] Pass `--cutie` (same as `--checkpoint cutie`).

Switching checkpoints unloads the old UNET from ComfyUI and loads the new one.
That first job after a switch is slower. Keep Moody jobs together and Cutie
jobs together when you can.

Same sampler either way:

```text
CLIP: qwen3vl_4b_bf16.safetensors (krea2)
VAE:  qwen_image_vae.safetensors
1024×1536, 8 steps, CFG 1, Euler Ancestral, beta
```

There are no always-on support LoRAs.
The two UNET names live in `config/checkpoints.json`.

```bash
python3 client/generate.py \
  --pod \
  --prompt-file /tmp/scene.txt \
  --lora ALIAS \
  --lora OTHER_ALIAS@0.70 \
  --seed 31001 \
  --out output/scene-name
```

Cutie instead of Moody:

```bash
python3 client/generate.py \
  --pod \
  --cutie \
  --prompt-file /tmp/scene.txt
```

Check the stack first:

```bash
python3 client/generate.py \
  --pod \
  --prompt-file /tmp/scene.txt \
  --lora ALIAS \
  --dry-run
```

One request makes one 1024×1536 image.

## Three machines

Default `--pod` is unchanged: one process, one `.env` Pod.

To spread work, pin the request and give each live client its own local port:

```bash
python3 client/generate.py --pod --ssh root@HOST:PORT --tunnel-port 18189 ...
```

`--comfy-url http://127.0.0.1:PORT` is fine too if that tunnel is already up.

Keep Moody jobs on one machine and Cutie jobs on the others. Do not stop these three Pods until chapter 13 images are finished.

Live numbers are in `config/generation_defaults.json`. If this page and that file disagree, the file wins.
LoRA names and files live in `config/lora_catalog.json`. How to pick them lived in two files that are not included.

## Where the file lands

`--out` is the local destination. Default: `output/`.

`--out output/scene-name` writes into that folder. Existing filenames get `_2`, `_3`, and so on. Nothing is overwritten.

`output/` is a gitignored folder on this local machine.

The client downloads the PNG here. A second copy stays on the network volume at `/workspace/runpod-slim/ComfyUI/output/`.

## Escalation

Stop and ask the user when:

- `POD_SSH_HOST` or `POD_SSH_PORT` is missing
- you cannot identify a live Pod
- no existing Pod starts with a GPU
- continuing would mean creating or reconfiguring infrastructure

Do not invent credentials, Pod IDs, or a new machine.

## If something goes wrong

| Problem                               | What to do                                                                               |
| ------------------------------------- | ---------------------------------------------------------------------------------------- |
| Missing SSH host or port              | Stop and ask the user.                                                                   |
| Pod is up but ComfyUI does not answer | Wait about four minutes. If it still fails, stop that Pod and try the next existing one. |
| Pod has no GPU                        | Stop it. Try the next existing Pod. Do not keep hitting resume.                          |
| Job failed, or no images returned     | Read the printed error. Confirm the prompt is non-empty. `--dry-run` the stack.          |
| Client timed out                      | The prompt may still finish. Check `/workspace/runpod-slim/ComfyUI/output/`.             |
| Missing PNG                           | Check `--out`. Default is `output/`.                                                     |
