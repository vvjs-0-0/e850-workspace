import hashlib
import json
import lzma
import re
from collections import defaultdict
from pathlib import Path

from debian.deb822 import Deb822, Packages, PkgRelation
from debian.debian_support import Version


WORK = Path('work')
SUITES = {
    'bookworm': 'https://deb.debian.org/debian',
    'bookworm-updates': 'https://deb.debian.org/debian',
    'bookworm-security': 'https://security.debian.org/debian-security',
}
TARGETS = (
    'xfce4', 'xfce4-terminal', 'xserver-xorg', 'xserver-xorg-video-fbdev',
    'xserver-xorg-input-libinput', 'xinit', 'dbus-x11', 'fonts-nanum',
)


def relations(value):
    return PkgRelation.parse_relations(value) if value else []


def satisfies(version, requirement):
    if requirement is None:
        return True
    if version is None:
        return False
    operator, bound = requirement
    version, bound = Version(version), Version(bound)
    return {'<<': version < bound, '<=': version <= bound, '=': version == bound,
            '>=': version >= bound, '>>': version > bound}[operator]


def index_by_name():
    packages = {}
    for suite, base in SUITES.items():
        index = WORK / f'xfce-{suite}-arm64.xz'
        release = (WORK / f'xfce-{suite}.InRelease').read_text(encoding='utf-8')
        sha_section = release.split('\nSHA256:\n', 1)[1]
        checksum = re.match(r' ([0-9a-f]{64})\s+(\d+)\s+main/binary-arm64/Packages.xz$',
                            next(line for line in sha_section.splitlines()
                                 if line.endswith(' main/binary-arm64/Packages.xz')))
        assert checksum and index.stat().st_size == int(checksum.group(2))
        assert hashlib.sha256(index.read_bytes()).hexdigest() == checksum.group(1)
        with lzma.open(index, 'rt', encoding='utf-8') as stream:
            for pkg in Packages.iter_paragraphs(stream, use_apt_pkg=False):
                name = pkg['Package']
                if name not in packages or Version(pkg['Version']) > Version(packages[name]['Version']):
                    packages[name] = {**pkg, 'base': base}
    return packages


def provides(pkg):
    for group in relations(pkg.get('Provides')):
        rel = group[0]
        yield rel['name'], rel['version'][1] if rel['version'] else None


with (WORK / 'e850-xfce-rootfs-status').open(encoding='utf-8') as stream:
    installed = {pkg['Package']: dict(pkg) for pkg in Deb822.iter_paragraphs(stream)
                 if pkg.get('Status', '').split()[-2:] == ['ok', 'installed']}
archive = index_by_name()
providers = defaultdict(list)
for pkg in archive.values():
    for name, version in provides(pkg):
        providers[name].append((pkg, version))

selected = {}
active = dict(installed)


def select(pkg):
    name = pkg['Package']
    if name in installed:
        assert Version(pkg['Version']) >= Version(installed[name]['Version']), name
    if name in selected:
        assert selected[name]['Version'] == pkg['Version'], name
    selected[name] = active[name] = pkg


def satisfied(group):
    for rel in group:
        name = rel['name']
        if name in active and satisfies(active[name]['Version'], rel['version']):
            return True
        for pkg in active.values():
            if any(alias == name and satisfies(version, rel['version']) for alias, version in provides(pkg)):
                return True
    return False


def candidates(group):
    for rel in group:
        name = rel['name']
        if name in archive and satisfies(archive[name]['Version'], rel['version']):
            yield archive[name]
        for pkg, version in providers[name]:
            if satisfies(version, rel['version']):
                yield pkg


for target in TARGETS:
    if target not in active:
        select(archive[target])

while True:
    count = len(selected)
    for name, pkg in list(active.items()):
        if active[name] is not pkg:
            continue
        for field in ('Pre-Depends', 'Depends'):
            for group in relations(pkg.get(field)):
                if satisfied(group):
                    continue
                candidate = next((item for item in candidates(group) if item['Package'] not in selected), None)
                if candidate is None:
                    raise RuntimeError(f"Unresolved: {name} {pkg['Version']} {field} {group}")
                select(candidate)
    if count == len(selected):
        break

for pkg in active.values():
    for field in ('Pre-Depends', 'Depends'):
        for group in relations(pkg.get(field)):
            assert satisfied(group), (pkg['Package'], field, group)

for name, pkg in active.items():
    for field in ('Conflicts', 'Breaks'):
        for group in relations(pkg.get(field)):
            for rel in group:
                for other_name, other in active.items():
                    if other_name == name or (name not in selected and other_name not in selected):
                        continue
                    versions = [other['Version']] if other_name == rel['name'] else []
                    versions.extend(version for alias, version in provides(other) if alias == rel['name'])
                    assert not any(satisfies(version, rel['version']) for version in versions), (name, field, other_name, rel)

entries = [{key: pkg[key] for key in ('Package', 'Version', 'Architecture', 'Filename', 'Size', 'SHA256', 'Installed-Size', 'base')}
           for _, pkg in sorted(selected.items())]
(WORK / 'e850-xfce-packages.json').write_text(json.dumps(entries, indent=2), encoding='utf-8')
repo = Path('outputs/e850-xfce')
repo.mkdir(parents=True, exist_ok=True)
with (repo / 'Packages').open('w', encoding='utf-8', newline='\n') as index:
    for _, pkg in sorted(selected.items()):
        record = Deb822({key: value for key, value in pkg.items() if key != 'base'})
        record['Filename'] = './debs/' + Path(pkg['Filename']).name
        index.write(record.dump() + '\n')
print(f'{len(installed)} original packages, {len(selected)} downloads, '
      f'{sum(int(pkg["Size"]) for pkg in entries) / 2**20:.1f} MiB downloads, '
      f'{sum(int(pkg["Installed-Size"]) for pkg in entries) / 1024:.1f} MiB unpacked')
print('Upgrades:', ', '.join(sorted(set(selected) & set(installed))))
