#!/usr/bin/env python3
"""Download a single development-only DOM implementation with a fixed digest."""

import subprocess

from deps import BUILD, fetch

REF = "6e2ae0ca56adc00f9e6e7d35971f22d676a454ff"
SHA = "0f4d0c736eac11c98c1d7b7a041a0c36c8d5aa706dfeae64d84747d8b333f3d3"


def install(target):
    try:
        return fetch(
            target, f"https://raw.githubusercontent.com/WebReflection/linkedom/{REF}/worker.js", SHA
        )
    except subprocess.CalledProcessError:
        # A separate path to the same upstream revision during raw host outages.
        return fetch(
            target,
            f"https://api.github.com/repos/WebReflection/linkedom/contents/worker.js?ref={REF}",
            SHA,
            headers=("Accept: application/vnd.github.raw+json",),
        )


if __name__ == "__main__":
    install(BUILD / "dev/linkedom.mjs")
