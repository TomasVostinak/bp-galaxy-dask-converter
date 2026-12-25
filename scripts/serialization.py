import dataclasses
import numpy as np

TYPE_KEY = "__type__"
SERIALIZABLE_CLASSES = {}

def serializable(cls):
    SERIALIZABLE_CLASSES[cls.__name__] = cls
    return cls

def serialize(obj):
    name = type(obj).__name__
    if SERIALIZABLE_CLASSES.get(name) is type(obj):
        if dataclasses.is_dataclass(obj):
            data = {f.name: serialize(getattr(obj, f.name)) for f in dataclasses.fields(obj)}
        elif hasattr(obj, "to_dict"):
            data = serialize(obj.to_dict())
        else:
            raise TypeError(
                f"Serializable class {name} must be a dataclass or implement to_dict()"
            )
        return {TYPE_KEY: name, **data}

    if isinstance(obj, dict):
        if not all(isinstance(k, str) for k in obj):
            raise TypeError("Dictionary keys must be strings")
        return {k: serialize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [serialize(v) for v in obj]
    if isinstance(obj, np.generic):
        return obj.item()
    if obj is None or isinstance(obj, (str, int, float, bool)):
        return obj

    raise TypeError(f"Cannot serialize object of type {name}")

def deserialize(data):
    if isinstance(data, list):
        return [deserialize(v) for v in data]
    if not isinstance(data, dict):
        return data

    values = {k: deserialize(v) for k, v in data.items() if k != TYPE_KEY}
    if TYPE_KEY not in data:
        return values

    name = data[TYPE_KEY]
    if name not in SERIALIZABLE_CLASSES:
        raise ValueError(f"Unknown type in JSON: {name}")

    cls = SERIALIZABLE_CLASSES[name]
    if hasattr(cls, "from_dict"):
        return cls.from_dict(values)
    return cls(**values)
