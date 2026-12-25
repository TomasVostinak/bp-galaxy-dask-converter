import json
from dataclasses import dataclass, field
from typing import Any, Dict
import s3fs
import xarray as xr

from scripts.serialization import serializable

@serializable
@dataclass
class RemoteDataset:
    s3_path: str
    s3: Dict[str, Any]
    metadata: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, values: dict):
        if "manifest" in values:
            with open(values["manifest"], "r", encoding="utf-8") as f:
                values = json.load(f)
        return cls(s3_path=values["s3_path"], s3=values["s3"], metadata=values.get("metadata", {}))

    def _store(self):
        fs = s3fs.S3FileSystem(
            key=self.s3["access_key"],
            secret=self.s3["secret_key"],
            client_kwargs={"endpoint_url": self.s3["endpoint_url"]},
        )
        return s3fs.S3Map(root=self.s3_path, s3=fs, check=False)

    def open(self) -> xr.Dataset:
        return xr.open_zarr(self._store(), consolidated=True)

    def save(self, ds: xr.Dataset) -> None:
        ds.to_zarr(self._store(), mode="w", consolidated=True)

    def derive(self, suffix: str) -> "RemoteDataset":
        base = self.s3_path.removesuffix(".zarr")
        return RemoteDataset(s3_path=f"{base}_{suffix}.zarr", s3=self.s3, metadata=self.metadata.copy())
