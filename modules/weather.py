from typing import Dict, List
import xarray as xr

from scripts.meta import galaxy_op

@galaxy_op(description="Multiplication from weather module")
def multiply(ds: xr.Dataset, factor: float = 2.0) -> xr.Dataset:
    return ds * factor