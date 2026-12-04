import json
import sys
import xarray as xr

import operations
from meta import REGISTERED_OPERATIONS
from models import RemoteDataset
from serialization import deserialize, serialize

def open_datasets(value, opened):
    if isinstance(value, RemoteDataset):
        opened.append(value)
        return value.open()
    if isinstance(value, list):
        return [open_datasets(v, opened) for v in value]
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
    if isinstance(value, dict):
        return {k: save_datasets(v, source, f"{suffix}_{k}") for k, v in value.items()}
    return value

def run(config):
    name = config["operation"]
    if name not in REGISTERED_OPERATIONS:
        raise ValueError(f"Unknown operation: {name}")
    operation = REGISTERED_OPERATIONS[name]

    opened = []
    kwargs = open_datasets(deserialize(config.get("params", {})), opened)
    operation["signature"].bind(**kwargs)

    print(f"Running operation '{name}' with arguments: {list(kwargs)}...")
    result = operation["func"](**kwargs)

    source = opened[0] if opened else None
    return serialize(save_datasets(result, source, name))

def main():
    if len(sys.argv) != 2:
        sys.exit("Usage: python runner.py params.json")
    with open(sys.argv[1]) as f:
        config = json.load(f)

    output = run(config)

    with open(config["output_json"], "w") as f:
        json.dump(output, f, indent=4)

if __name__ == "__main__":
    main()
