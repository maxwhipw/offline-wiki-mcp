def format_bytes(count: float) -> str:
    """Decimal units, matching what drive makers and most download pages show."""
    if count >= 1e9:
        return f"{count / 1e9:.1f} GB"
    if count >= 1e6:
        return f"{count / 1e6:.1f} MB"
    return f"{count / 1e3:.0f} kB"
