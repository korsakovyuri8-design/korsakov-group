#!/usr/bin/env python3
"""Install the pinned official Linux Android SDK tooling needed for this build."""
import argparse
import hashlib
import os
import pathlib
import shutil
import subprocess
import tempfile
import urllib.parse
import urllib.request
import zipfile

TOOLS_URL = 'https://dl.google.com/android/repository/commandlinetools-linux-13114758_latest.zip'
TOOLS_SHA256 = '7ec965280a073311c339e571cd5de778b9975026cfcbe79f2b1cdcb1e15317ee'
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--sdk-root', required=True, type=pathlib.Path)
parser.add_argument('--accept-licenses', action='store_true', help='Accept the Android SDK licenses for this build environment')
args = parser.parse_args()
if not args.accept_licenses:
    parser.error('Review the Android SDK licenses and pass --accept-licenses, or install the SDK packages yourself')
sdk = args.sdk_root.resolve()
sdk.mkdir(parents=True, exist_ok=True)
tools = sdk / 'cmdline-tools/19.0'
manager = tools / 'bin/sdkmanager'
if not manager.is_file():
    with tempfile.TemporaryDirectory(prefix='atlas-sdk-') as temporary:
        archive_path = pathlib.Path(temporary) / 'commandline-tools.zip'
        digest = hashlib.sha256()
        with urllib.request.urlopen(TOOLS_URL, timeout=60) as response, archive_path.open('wb') as output:
            while chunk := response.read(1024 * 1024):
                output.write(chunk)
                digest.update(chunk)
        if digest.hexdigest() != TOOLS_SHA256:
            raise SystemExit('Google command-line tools checksum verification failed')
        with zipfile.ZipFile(archive_path) as archive:
            for member in archive.infolist():
                relative = pathlib.PurePosixPath(member.filename)
                if relative.is_absolute() or '..' in relative.parts:
                    raise SystemExit('Unsafe SDK archive path')
                relative = relative.relative_to('cmdline-tools')
                if not relative.parts:
                    continue
                target = tools / relative
                if member.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(member) as source, target.open('wb') as output:
                        shutil.copyfileobj(source, output)
                    if mode := member.external_attr >> 16:
                        target.chmod(mode & 0o777)
    print('Verified and installed Google command-line tools 19.0')

# Honor an already configured environment proxy through sdkmanager's supported
# options. Do not introduce a new proxy, bypass the allowlist, or disable TLS.
proxy = urllib.parse.urlparse(urllib.request.getproxies().get('https', ''))
network_options = []
if proxy.hostname:
    if proxy.username or proxy.password:
        raise SystemExit('A credentialed environment proxy needs separate SDK configuration; credentials will not be put in CLI arguments')
    network_options = ['--proxy=http', '--proxy_host=' + proxy.hostname, '--proxy_port=' + str(proxy.port or 80)]
command = [str(manager), '--sdk_root=' + str(sdk), *network_options]
subprocess.run(command + ['--licenses'], input='y\n' * 100, text=True, stdout=subprocess.DEVNULL, check=True)
subprocess.run(command + ['platforms;android-36', 'build-tools;35.0.0', 'platform-tools'], check=True)
print('Android SDK 36, Build Tools 35.0.0 and platform tools are installed')
