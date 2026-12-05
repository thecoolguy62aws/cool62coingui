# SPDX-FileCopyrightText: © 2026 thecoolguy62aws
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Print the download URL of the latest Tor Expert Bundle for an architecture."""

import re
import sys
import urllib.request

DEFAULT_ARCH = "windows-x86_64"
USER_AGENT = {"User-Agent": "Mozilla/5.0"}
DOWNLOAD_PAGES = (
    "https://download.torproject.org/tor/",
    "https://www.torproject.org/download/tor/",
)
DIST_URL = "https://dist.torproject.org/torbrowser/"
KNOWN_ARCHES = {
    "android-aarch64",
    "android-armv7",
    "android-x86_64",
    "linux-aarch64",
    "linux-x86_64",
    "macos-aarch64",
    "macos-x86_64",
    "windows-i686",
    "windows-x86_64",
}


def fetch(url):
    request = urllib.request.Request(url, headers=USER_AGENT)
    with urllib.request.urlopen(request, timeout=15) as response:
        return response.read().decode("utf-8", errors="ignore")


def version_key(version):
    return tuple(int(part) for part in version.split("."))


def find_urls(arch):
    bundle_re = re.compile(
        r"https?://[^\s\"'<>]+tor-expert-bundle-"
        + re.escape(arch)
        + r"-(?P<version>\d+\.\d+(?:\.\d+)?)\.tar\.gz"
    )

    found = {}
    for page in DOWNLOAD_PAGES:
        try:
            for url, version in bundle_re.findall(fetch(page)):
                found[version] = url
        except Exception:
            pass

    if not found and arch in KNOWN_ARCHES:
        # The download page does not always list every bundle, so fall back to
        # the version directories on the distribution server.
        try:
            listing = fetch(DIST_URL)
            for version in re.findall(r'href="(\d+\.\d+(?:\.\d+)?)/"', listing):
                found[version] = (
                    f"{DIST_URL}{version}/"
                    f"tor-expert-bundle-{arch}-{version}.tar.gz"
                )
        except Exception:
            pass

    if not found:
        return ""

    latest = max(found, key=version_key)
    return found[latest]


def main():
    arch = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_ARCH
    url = find_urls(arch)
    if not url:
        return 1
    print(url)
    return 0


if __name__ == "__main__":
    sys.exit(main())
