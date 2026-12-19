#!/usr/bin/env python3
"""Download a single development-only DOM implementation with a fixed digest."""

from deps import BUILD, fetch

REF = "6e2ae0ca56adc00f9e6e7d35971f22d676a454ff"
SHA = "0f4d0c736eac11c98c1d7b7a041a0c36c8d5aa706dfeae64d84747d8b333f3d3"

if __name__ == "__main__":
    fetch(
        BUILD / "dev/linkedom.mjs",
        f"https://raw.githubusercontent.com/WebReflection/linkedom/{REF}/worker.js",
        SHA,
    )
