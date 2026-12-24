# Copyright 2026 Open Source Robotics Foundation, Inc.
# Licensed under the Apache License, Version 2.0

"""
Fill in the new package checklist from the rosdistro REVIEW_GUIDELINES.md.

The layout here must match the template in that document exactly. Boxes are
only checked for facts which can be verified mechanically.
"""

import re
from typing import List
from typing import Optional

from rosdistro_reviewer.source_scan import is_osi_approved
from rosdistro_reviewer.source_scan import PackageInfo
from rosdistro_reviewer.source_scan import SourceScan
from rosdistro_reviewer.source_scan import suggest_spdx_ids


def _box(checked: bool) -> str:
    return '[x]' if checked else '[ ]'


def _web_url(url: str) -> str:
    return url[:-4] if url.endswith('.git') else url


def _file_link(url: str, commit: Optional[str], path: str) -> str:
    web = _web_url(url)
    if commit and web.startswith('https://github.com/'):
        return f'[{path}]({web}/blob/{commit}/{path})'
    return path


def _license_link(license_id: str) -> str:
    if not is_osi_approved(license_id) or ' ' in license_id:
        suggestions = suggest_spdx_ids(license_id)
        if suggestions:
            spelled = ' or '.join(f'`{s}`' for s in suggestions)
            return (
                f'{license_id}: not an SPDX identifier, '
                f'use {spelled} instead')
        return f'{license_id}: not recognized, please verify'
    slug = re.sub(r'-(only|or-later)$', '', license_id)
    slug = slug.lower().replace('.', '-')
    return f'{license_id}: https://opensource.org/license/{slug}'


def _path_in_repo(package: PackageInfo, name: str) -> str:
    return name if package.path == '.' else f'{package.path}/{name}'


def _is_valid_name(name: str) -> bool:
    return bool(
        len(name) >= 2 and
        re.match(r'^[a-z][a-z0-9_]*$', name) and
        '__' not in name)


def _details(title: str, command: str, output: List[str]) -> List[str]:
    return [
        f'<details><summary>{title}</summary>',
        '',
        '```console',
        f'$ {command}',
        *output,
        '```',
        '</details>',
    ]


def render_checklist(url: str, scan: Optional[SourceScan]) -> str:
    """
    Render the new package review checklist.

    :param url: URL of the source repository.
    :param scan: Results of inspecting the repository, or None if it could
      not be fetched.
    :returns: The checklist in markdown.
    """
    packages = scan.packages if scan else ()
    commit = scan.commit if scan else None
    top_files = scan.top_level_license_files if scan else ()
    package_files = [
        _file_link(url, commit, _path_in_repo(package, name))
        for package in packages if package.path != '.'
        for name in package.license_files
    ]
    all_packages_have_files = bool(packages) and all(
        package.license_files for package in packages
        if package.path != '.') and bool(package_files)

    licenses = sorted({
        license_id for package in packages
        for license_id in package.licenses if license_id})
    all_approved = bool(licenses) and all(
        is_osi_approved(license_id) for license_id in licenses)
    all_listed = all_approved and all(
        package.licenses and all(package.licenses) for package in packages)

    all_names_valid = bool(packages) and all(
        _is_valid_name(package.name) for package in packages)

    lines = [
        f'- {_box(bool(top_files) or all_packages_have_files)} '
        'At least one of the following must be present',
        f'  - {_box(bool(top_files))} Top level license file: ' +
        ', '.join(_file_link(url, commit, name) for name in top_files),
        f'  - {_box(all_packages_have_files)} Per package license files: ' +
        ', '.join(package_files),
        f'- {_box(all_approved)} License is '
        '[OSI-approved](https://opensource.org/licenses):',
        *(f'  - {_license_link(license_id)}' for license_id in licenses),
        f'- {_box(all_listed)} License correctly listed in package.xmls',
        f'- {_box(scan is not None)} Public source repo: {_web_url(url)}',
        f'- {_box(bool(packages))} Source repository contains ROS packages',
        f'- {_box(all_names_valid)} Each package meets '
        '[REP-144](https://reps.openrobotics.org/rep-0144/) naming '
        'conventions',
        '',
        *_details(
            'Package name details',
            'find . -name "package.xml" -exec grep --color=auto -e "<name>" '
            '"{}" ";"',
            [line for package in packages for line in package.name_lines]),
        '',
        *_details(
            'License details',
            'find . -name "package.xml" -exec grep --color=auto -e '
            '"<license>" "{}" "+"',
            [
                f'./{_path_in_repo(package, "package.xml")}:{line}'
                for package in packages for line in package.license_lines
            ]),
    ]
    return '\n'.join(line.rstrip() for line in lines)
