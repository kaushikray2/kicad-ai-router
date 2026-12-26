# Copyright (C) 2026 SiliconBrane Inc.
#
# This file is part of KiCad AI Router.
#
# KiCad AI Router is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# KiCad AI Router is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with KiCad AI Router. If not, see <https://www.gnu.org/licenses/>.
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""refs #327 (D26): the committed package index and every place that
states the version must agree. CI's package job rebuilds pcm-repo/
before checking it, so it can't see a stale committed index; this
reads what is committed.
Run: python3 tests/test_release_consistency.py"""
import hashlib, json, os, re

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))

def _text(*p):
    with open(os.path.join(ROOT, *p), encoding='utf-8') as f: return f.read()

def _bytes(*p):
    with open(os.path.join(ROOT, *p), 'rb') as f: return f.read()

def _version():
    return re.search(r"^VERSION = '([^']+)'", _text('build_package.py'), re.M).group(1)

def test_01_version_strings_agree():
    v = _version()
    found = {
        'docker/server.py': re.findall(r"^BACKEND_VERSION = '([^']+)'", _text('docker', 'server.py'), re.M),
        'docker-compose.yaml': re.findall(r'image: ai-router-backend:(\S+)', _text('docker', 'docker-compose.yaml')),
        'README badge': re.findall(r'badge/version-v([0-9.]+)-', _text('README.md')),
        'README package': re.findall(r'pcm-repo/ai-router-([0-9.]+)\.zip', _text('README.md')),
        'web UI cache keys': sorted(set(re.findall(r'\?v=([0-9.]+)"', _text('docker', 'web', 'index.html')))),
    }
    assert all(f == [v] for f in found.values()), (v, found)

def test_02_committed_index_matches_the_committed_package():
    v = _version()
    (entry,) = json.loads(_text('pcm-repo', 'packages.json'))['packages'][0]['versions']
    blob = _bytes('pcm-repo', 'ai-router-%s.zip' % v)
    assert entry['version'] == v and entry['download_url'].endswith('/ai-router-%s.zip' % v), entry
    assert entry['download_sha256'] == hashlib.sha256(blob).hexdigest() and entry['download_size'] == len(blob), entry
    # hashed as served from GitHub: LF, whatever this checkout uses
    index = _bytes('pcm-repo', 'packages.json').replace(b'\r\n', b'\n')
    assert json.loads(_text('pcm-repo', 'repository.json'))['packages']['sha256'] == hashlib.sha256(index).hexdigest()

if __name__ == '__main__':
    test_01_version_strings_agree(); test_02_committed_index_matches_the_committed_package()
    print('PASS test_release_consistency')
