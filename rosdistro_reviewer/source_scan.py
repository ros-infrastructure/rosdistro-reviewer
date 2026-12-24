# Copyright 2026 Open Source Robotics Foundation, Inc.
# Licensed under the Apache License, Version 2.0

from pathlib import Path
import re
import tempfile
from typing import List
from typing import NamedTuple
from typing import Optional
from typing import Tuple
import xml.etree.ElementTree as ET  # noqa: N817

from git import GitCommandError
from git import Repo

# SPDX identifiers of commonly used licenses which are approved by the OSI.
# See https://opensource.org/licenses
OSI_APPROVED_LICENSES = frozenset({
    '0BSD',
    'AFL-3.0',
    'AGPL-3.0-only',
    'AGPL-3.0-or-later',
    'Apache-2.0',
    'Artistic-2.0',
    'BSD-1-Clause',
    'BSD-2-Clause',
    'BSD-2-Clause-Patent',
    'BSD-3-Clause',
    'BSL-1.0',
    'CC0-1.0',
    'EPL-1.0',
    'EPL-2.0',
    'EUPL-1.2',
    'GPL-2.0-only',
    'GPL-2.0-or-later',
    'GPL-3.0-only',
    'GPL-3.0-or-later',
    'ISC',
    'LGPL-2.1-only',
    'LGPL-2.1-or-later',
    'LGPL-3.0-only',
    'LGPL-3.0-or-later',
    'MIT',
    'MIT-0',
    'MPL-2.0',
    'MS-PL',
    'NCSA',
    'OFL-1.1',
    'PostgreSQL',
    'Unlicense',
    'UPL-1.0',
    'Zlib',
})

# Common spellings of licenses, mapped to the SPDX identifiers they likely
# mean. Keys are normalized with _normalize_license_name. A spelling that
# doesn't pick one identifier maps to each of the candidates.
_LICENSE_ALIASES = {
    'apache': ('Apache-2.0',),
    'apache2': ('Apache-2.0',),
    'apache2.0': ('Apache-2.0',),
    'asl2.0': ('Apache-2.0',),
    'bsd': ('BSD-2-Clause', 'BSD-3-Clause'),
    'bsd2': ('BSD-2-Clause',),
    'bsd2clause': ('BSD-2-Clause',),
    '2clausebsd': ('BSD-2-Clause',),
    'simplifiedbsd': ('BSD-2-Clause',),
    'bsd3': ('BSD-3-Clause',),
    'bsd3clause': ('BSD-3-Clause',),
    '3clausebsd': ('BSD-3-Clause',),
    'newbsd': ('BSD-3-Clause',),
    'modifiedbsd': ('BSD-3-Clause',),
    'boost': ('BSL-1.0',),
    'boostsoftware': ('BSL-1.0',),
    'boostsoftware1.0': ('BSL-1.0',),
    'bsl1.0': ('BSL-1.0',),
    'cc0': ('CC0-1.0',),
    'eclipsepublic2.0': ('EPL-2.0',),
    'epl2.0': ('EPL-2.0',),
    'epl2': ('EPL-2.0',),
    'gpl2': ('GPL-2.0-only', 'GPL-2.0-or-later'),
    'gpl2.0': ('GPL-2.0-only', 'GPL-2.0-or-later'),
    'gpl3': ('GPL-3.0-only', 'GPL-3.0-or-later'),
    'gpl3.0': ('GPL-3.0-only', 'GPL-3.0-or-later'),
    'lgpl2.1': ('LGPL-2.1-only', 'LGPL-2.1-or-later'),
    'lgpl3': ('LGPL-3.0-only', 'LGPL-3.0-or-later'),
    'lgpl3.0': ('LGPL-3.0-only', 'LGPL-3.0-or-later'),
    'mit': ('MIT',),
    'mozillapublic2.0': ('MPL-2.0',),
    'mpl2': ('MPL-2.0',),
    'mpl2.0': ('MPL-2.0',),
    'unlicense': ('Unlicense',),
}

_SPDX_BY_LOWER = {
    license_id.lower(): license_id for license_id in OSI_APPROVED_LICENSES}

LICENSE_FILE_PATTERN = re.compile(
    r'^(licen[sc]e|copying)([-_.].*)?$', re.IGNORECASE)

# Directories which never contain packages that are part of the release
IGNORED_DIRECTORIES = frozenset({'.git', '.github'})


class PackageInfo(NamedTuple):
    """Metadata gathered from a package manifest in a source repository."""

    name: str
    licenses: Tuple[str, ...]
    path: str
    license_files: Tuple[str, ...]
    name_lines: Tuple[str, ...] = ()
    license_lines: Tuple[str, ...] = ()


class SourceScan(NamedTuple):
    """Result of inspecting a source repository for ROS packages."""

    top_level_license_files: Tuple[str, ...]
    packages: Tuple[PackageInfo, ...]
    commit: Optional[str] = None


def is_osi_approved(license_expr: str) -> Optional[bool]:
    """
    Determine if every license in an SPDX expression is OSI-approved.

    :param license_expr: The contents of a package manifest license tag.
    :returns: True or False if the license can be determined to be approved
      or not, or None if the identifiers could not be recognized.
    """
    ids = [
        token for token in re.split(r'[\s()]+', license_expr.strip())
        if token and token.upper() not in ('AND', 'OR', 'WITH')
    ]
    if not ids:
        return None
    if all(i in OSI_APPROVED_LICENSES for i in ids):
        return True
    return None


def _normalize_license_name(name: str) -> str:
    name = name.lower().replace('licence', 'license')
    name = re.sub(r'\b(the|license|version)\b', ' ', name)
    name = re.sub(r'[\s,_-]+', '', name)
    # 'v2' or 'v2.0' is the same as '2' or '2.0'
    return re.sub(r'v(?=\d)', '', name)


def suggest_spdx_ids(license_expr: str) -> Tuple[str, ...]:
    """
    Suggest SPDX identifiers for a license which isn't spelled as one.

    :param license_expr: The contents of a package manifest license tag.
    :returns: The identifiers the license likely means, or an empty tuple
      if it is already an approved identifier or isn't recognized.
    """
    license_expr = license_expr.strip()
    if is_osi_approved(license_expr):
        return ()
    exact = _SPDX_BY_LOWER.get(license_expr.lower())
    if exact:
        return (exact,)
    return _LICENSE_ALIASES.get(_normalize_license_name(license_expr), ())


def _find_license_files(directory: Path) -> Tuple[str, ...]:
    return tuple(sorted(
        entry.name for entry in directory.iterdir()
        if entry.is_file() and LICENSE_FILE_PATTERN.match(entry.name)))


def _matching_lines(text: str, needle: str) -> Tuple[str, ...]:
    return tuple(
        line.rstrip() for line in text.splitlines() if needle in line)


def _parse_manifest(root: Path, manifest: Path) -> Optional[PackageInfo]:
    try:
        text = manifest.read_text(encoding='utf-8', errors='replace')
        tree = ET.parse(manifest)
    except (ET.ParseError, OSError):
        return None

    name = (tree.findtext('name') or '').strip()
    if not name:
        return None
    licenses = tuple(
        (elem.text or '').strip() for elem in tree.findall('license'))
    return PackageInfo(
        name=name,
        licenses=licenses,
        path=manifest.parent.relative_to(root).as_posix(),
        license_files=_find_license_files(manifest.parent),
        name_lines=_matching_lines(text, '<name>'),
        license_lines=_matching_lines(text, '<license'))


def scan_source(
    root: Path,
    commit: Optional[str] = None,
) -> SourceScan:
    """
    Inspect a checkout of a source repository.

    :param root: The root directory of the checked out repository.
    :param commit: The hash of the commit which is checked out.
    :returns: The license files and ROS packages found.
    """
    packages: List[PackageInfo] = []
    stack = [root]
    while stack:
        current = stack.pop()
        if (current / 'package.xml').is_file():
            info = _parse_manifest(root, current / 'package.xml')
            if info:
                packages.append(info)
            # Packages are not nested
            continue
        stack.extend(
            entry for entry in current.iterdir()
            if entry.is_dir() and not entry.is_symlink() and
            entry.name not in IGNORED_DIRECTORIES and
            not (entry / 'COLCON_IGNORE').exists() and
            not (entry / 'AMENT_IGNORE').exists())

    return SourceScan(
        top_level_license_files=_find_license_files(root),
        packages=tuple(sorted(packages, key=lambda p: p.path)),
        commit=commit)


def fetch_and_scan(url: str, version: Optional[str]) -> Optional[SourceScan]:
    """
    Shallow-clone a source repository and inspect it.

    Only anonymous HTTPS access is attempted, and nothing in the repository
    is executed.

    :param url: URL of the source repository.
    :param version: Branch or tag to check out, or None for the default.
    :returns: The scan results, or None if the repository could not be fetched.
    """
    if not url.startswith('https://'):
        return None
    with tempfile.TemporaryDirectory(prefix='rosdistro-reviewer-') as tmp:
        dest = Path(tmp) / 'src'
        try:
            with Repo.clone_from(
                url, str(dest), depth=1,
                env={'GIT_TERMINAL_PROMPT': '0'},
                branch=str(version) if version else None,
            ) as repo:
                commit = repo.head.commit.hexsha
        except GitCommandError:
            return None
        return scan_source(dest, commit)
