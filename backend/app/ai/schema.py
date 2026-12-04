def compact_provider_schema(schema: dict) -> dict:
    """Keep the wire grammar small and enforce detailed rules with the local model."""
    local_only = {"default", "pattern", "minLength", "maxLength", "minItems", "maxItems", "minimum", "maximum"}
    result = {}
    for key, value in schema.items():
        if key in local_only:
            continue
        if key in {"properties", "$defs"}:
            value = {name: compact_provider_schema(child) for name, child in value.items()}
        elif key == "items":
            value = compact_provider_schema(value)
        elif key == "anyOf":
            value = [compact_provider_schema(child) for child in value]
        result[key] = value
    return result

