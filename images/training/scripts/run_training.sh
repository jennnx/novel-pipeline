#!/usr/bin/env bash
set -Eeuo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

[[ "${TRAINING_ARMED:-}" == "1" ]] || die "internal runner is not armed; use dryrun.sh, train.sh, or resume.sh"
[[ $# -ge 4 ]] || die "usage: run_training.sh STEPS OUTPUT_DIR OUTPUT_NAME LOG_FILE [RESUME_STATE]"

steps="$1"
run_output="$2"
output_name="$3"
log_file="$4"
resume_state="${5:-}"

mkdir -p "$run_output" "$(dirname "$log_file")"

args=(
  "$ACCELERATE" launch
  --num_processes 1
  --num_machines 1
  --num_cpu_threads_per_process 1
  --mixed_precision bf16
  --dynamo_backend no
  "$MUSUBI_ROOT/krea2_train_network.py"
  --dit "$KREA_RAW"
  --vae "$QWEN_VAE"
  --dataset_config "$DATASET_CONFIG"
  --sdpa
  --mixed_precision bf16
  --save_precision bf16
  --timestep_sampling krea2_shift
  --weighting_scheme none
  --optimizer_type AdamW
  --learning_rate 1e-4
  --lr_scheduler constant
  --lr_warmup_steps 0
  --gradient_accumulation_steps 1
  --max_data_loader_n_workers 2
  --persistent_data_loader_workers
  --network_module networks.lora_krea2
  --network_dim 32
  --network_alpha 32
  --max_train_steps "$steps"
  --save_every_n_steps 200
  --save_last_n_steps 800
  --save_state
  --save_last_n_steps_state 1
  --seed 42
  --output_dir "$run_output"
  --output_name "$output_name"
  --metadata_title "Character A character v1"
  --metadata_description "Krea 2 Raw BF16 character identity LoRA; trigger: character-a character"
)

if [[ -n "$resume_state" ]]; then
  args+=(--resume "$resume_state")
fi

printf 'Starting %s steps. Log: %s\n' "$steps" "$log_file"
"${args[@]}" 2>&1 | tee "$log_file"
