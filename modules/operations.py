from typing import Dict, List
import xarray as xr

from scripts.meta import galaxy_op

@galaxy_op(description="Multiplies the dataset by a given factor")
def multiply(ds: xr.Dataset, factor: float = 2.0) -> xr.Dataset:
    return ds * factor

@galaxy_op(description="Computes the difference between two datasets")
def subtract(ds1: xr.Dataset, ds2: xr.Dataset) -> xr.Dataset:
    return ds1 - ds2

@galaxy_op(description="Concatenates multiple datasets into one")
def concatenate(datasets: List[xr.Dataset], dim: str = "time") -> xr.Dataset:
    return xr.concat(datasets, dim=dim)

@galaxy_op(description="Weighted sum of named datasets")
def weighted_sum(datasets: Dict[str, xr.Dataset], weights: Dict[str, float]) -> xr.Dataset:
    if not datasets or datasets.keys() != weights.keys():
        raise ValueError("'datasets' and 'weights' must be non-empty and have the same keys")
    terms = [datasets[name] * weights[name] for name in datasets]
    return sum(terms[1:], start=terms[0])
