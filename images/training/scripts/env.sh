#!/usr/bin/env bash

export TRAINING_ROOT="/workspace/lora-training"
export MUSUBI_ROOT="$TRAINING_ROOT/musubi-tuner"
export VENV_ROOT="$TRAINING_ROOT/venv"
export CHARACTER_ROOT="$TRAINING_ROOT/character-a/v1"
export DATASET_DIR="$CHARACTER_ROOT/images"
export DATASET_CONFIG="$CHARACTER_ROOT/config/dataset.toml"
export DATASET_MANIFEST="$CHARACTER_ROOT/manifests/dataset.json"
export MUSUBI_CACHE_DIR="$CHARACTER_ROOT/cache"
export OUTPUT_DIR="$CHARACTER_ROOT/output/training"
export DRYRUN_OUTPUT_DIR="$CHARACTER_ROOT/output/dryrun"
export LOG_DIR="$CHARACTER_ROOT/logs"
export LOCK_DIR="$CHARACTER_ROOT/locks"

export KREA_RAW="/workspace/models/diffusion_models/Krea-2-Raw-BF16.safetensors"
export QWEN3_VL="/workspace/models/text_encoders/qwen3vl_4b_bf16.safetensors"
export QWEN_VAE="/workspace/models/vae/qwen_image_vae.safetensors"

export HF_HOME="$TRAINING_ROOT/cache/huggingface"
export HUGGINGFACE_HUB_CACHE="$HF_HOME/hub"
export TORCH_HOME="$TRAINING_ROOT/cache/torch"
export PIP_CACHE_DIR="$TRAINING_ROOT/cache/pip"
export PYTHONUNBUFFERED=1
export TOKENIZERS_PARALLELISM=false

export PY="$VENV_ROOT/bin/python"
export ACCELERATE="$VENV_ROOT/bin/accelerate"
