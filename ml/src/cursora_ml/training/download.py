"""Download the CaptchaSolve30k splits the random forest trains on into ``ml/data/``.

Pinned to one dataset commit (the same as ``notebooks/baseline.py``), so a retrain sees the same
humans; a dataset update must be an explicit change of ``DATASET_REVISION``. Existing files are
skipped. Needs ``huggingface-hub`` (the ``train`` dependency group).

From the repo root: ``pnpm ml:data``.
"""

import argparse
from collections.abc import Sequence
from pathlib import Path

DATASET_REPO = "Capycap-AI/CaptchaSolve30k"
DATASET_REVISION = "c273c662488def85b4a240e67776a12b4dbc9913"
SPLITS = ("train", "validation")


def download(target: Path) -> list[Path]:
    # Imported here so train_rf can read DATASET_REVISION without the download dependency.
    from huggingface_hub import hf_hub_download

    target.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for split in SPLITS:
        path = target / f"{split}.jsonl"
        if path.exists():
            print(f"skip {path} (exists)")
        else:
            print(f"downloading {split}.jsonl ...")
            hf_hub_download(
                repo_id=DATASET_REPO,
                repo_type="dataset",
                filename=f"{split}.jsonl",
                revision=DATASET_REVISION,
                local_dir=target,
            )
        paths.append(path)
    return paths


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target-dir", default="ml/data/captchasolve30k")
    download(Path(parser.parse_args(argv).target_dir))


if __name__ == "__main__":
    main()
