import inspect
from typing import get_origin, get_args, List
import xarray as xr

REGISTERED_OPERATIONS = {}

def galaxy_op(name=None, description=""):
    def decorator(func):
        func_name = name or func.__name__
        mod_name = func.__module__.split(".")[-1]

        full_name = f"{mod_name}_{func_name}"

        REGISTERED_OPERATIONS[full_name] = {
            "func": func,
            "name": func_name,
            "module": mod_name,
            "full_name": full_name,
            "description": description or func.__doc__ or "",
            "signature": inspect.signature(func)
        }
        return func
    return decorator
