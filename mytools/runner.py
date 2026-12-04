import json
import sys
import os
import xarray as xr

import operations
from meta import REGISTERED_OPERATIONS
from models import RemoteDataset
from serialization import deserialize, serialize

def open_datasets(value, opened):
    if isinstance(value, str) and os.path.isfile(value):
        try:
            with open(value, "r", encoding="utf-8") as f:
                content = json.load(f)
            value = deserialize(content)
        except Exception:
            pass
    if isinstance(value, RemoteDataset):
        opened.append(value)
        return value.open()
    if isinstance(value, list):
        return [open_datasets(v, opened) for v in value]
    if isinstance(value, tuple):
        return tuple(open_datasets(v, opened) for v in value)
    if isinstance(value, dict):
        return {k: open_datasets(v, opened) for k, v in value.items()}
    return value

def save_datasets(value, source, suffix):
    if isinstance(value, xr.Dataset):
        if source is None:
            raise RuntimeError("No input dataset, cannot determine where to save the output")
        target = source.derive(suffix)
        target.save(value)
        print(f"Output saved to S3: {target.s3_path}")
        return target
    if isinstance(value, list):
        return [save_datasets(v, source, f"{suffix}_{i}") for i, v in enumerate(value)]
    if isinstance(value, tuple):
        return tuple(save_datasets(v, source, f"{suffix}_{i}") for i, v in enumerate(value))
    if isinstance(value, dict):
        return {k: save_datasets(v, source, f"{suffix}_{k}") for k, v in value.items()}
    return value

def run(config):
    name = config.get("operation")
    if not name or name not in REGISTERED_OPERATIONS:
        raise ValueError(f"Unknown or missing operation: '{name}'")
    operation = REGISTERED_OPERATIONS[name]

    opened = []
    raw_params = deserialize(config.get("params", {}))
    kwargs = open_datasets(raw_params, opened)

    operation["signature"].bind(**kwargs)

    print(f"Running operation '{name}' with arguments: {list(kwargs)}...")
    result = operation["func"](**kwargs)

    source = opened[0] if opened else None
    return serialize(save_datasets(result, source, name))

def main():
    if len(sys.argv) != 2:
        sys.exit("Usage: python runner.py params.json")

    config_path = sys.argv[1]
    with open(config_path, "r", encoding="utf-8") as f:
        config = json.load(f)

    output = run(config)

    output_path = config.get("output_json", "output.json")
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=4)

    print(f"Metadata written to {output_path}")

if __name__ == "__main__":
    main()
