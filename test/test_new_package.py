# Copyright 2026 Open Source Robotics Foundation, Inc.
# Licensed under the Apache License, Version 2.0

from pathlib import Path
from unittest.mock import patch

from git import Repo
import pytest
from rosdistro_reviewer.element_analyzer.rosdistro import _check_new_packages
from rosdistro_reviewer.new_package import render_checklist
from rosdistro_reviewer.review import Recommendation
from rosdistro_reviewer.review import Review
from rosdistro_reviewer.source_scan import fetch_and_scan
from rosdistro_reviewer.source_scan import scan_source
from rosdistro_reviewer.yaml_lines import AnnotatedSafeLoader
import yaml

URL = 'https://github.com/example/foo.git'

EXPECTED = """\
- [x] At least one of the following must be present
  - [x] Top level license file: [LICENSE](https://github.com/example/foo/blob/abc/LICENSE)
  - [ ] Per package license files:
- [x] License is [OSI-approved](https://opensource.org/licenses):
  - Apache-2.0: https://opensource.org/license/apache-2-0
- [x] License correctly listed in package.xmls
- [x] Public source repo: https://github.com/example/foo
- [x] Source repository contains ROS packages
- [x] Each package meets [REP-144](https://reps.openrobotics.org/rep-0144/) naming conventions

<details><summary>Package name details</summary>

```console
$ find . -name "package.xml" -exec grep --color=auto -e "<name>" "{}" ";"
  <name>foo</name>
```
</details>

<details><summary>License details</summary>

```console
$ find . -name "package.xml" -exec grep --color=auto -e "<license>" "{}" "+"
./foo/package.xml:  <license>Apache-2.0</license>
```
</details>"""  # noqa: E501


def _write_package(root: Path, name: str, license_id: str):
    path = root / name
    path.mkdir()
    (path / 'package.xml').write_text(
        '<package format="3">\n'
        f'  <name>{name}</name>\n'
        f'  <license>{license_id}</license>\n'
        '</package>\n')


def test_render(tmp_path):
    (tmp_path / 'LICENSE').write_text('')
    (tmp_path / 'NOTICE').write_text('')
    _write_package(tmp_path, 'foo', 'Apache-2.0')

    assert render_checklist(URL, scan_source(tmp_path, 'abc')) == EXPECTED


def test_render_problems(tmp_path):
    _write_package(tmp_path, 'Bad', 'BSD')

    result = render_checklist(URL, scan_source(tmp_path, 'abc'))

    assert '- [ ] At least one of the following' in result
    assert '- [ ] License is [OSI-approved]' in result
    assert (
        '  - BSD: not an SPDX identifier, use `BSD-2-Clause` or '
        '`BSD-3-Clause` instead') in result
    assert '- [ ] Each package meets' in result


def test_render_fetch_failure():
    result = render_checklist(URL, None)

    assert '[x]' not in result


def test_fetch_requires_https(tmp_path):
    Repo.init(tmp_path).close()
    assert fetch_and_scan(str(tmp_path), None) is None


def test_analyze_new_repository():
    index = {
        distro: {f'{distro}/distribution.yaml': yaml.load(
            f'foo:\n  source:\n    url: {URL}\n    version: main\n',
            Loader=AnnotatedSafeLoader)}
        for distro in ('jazzy', 'rolling')
    }
    criteria = []

    with patch(
        'rosdistro_reviewer.element_analyzer.rosdistro.fetch_and_scan',
        return_value=None,
    ) as fetch:
        _check_new_packages(criteria, index)

    fetch.assert_called_once_with(URL, 'main')
    assert len(criteria) == 1
    assert criteria[0].recommendation == Recommendation.NEUTRAL

    review = Review()
    review.elements['rosdistro'] = criteria
    summary = review.summarize()
    assert "New repository 'foo' (jazzy, rolling) needs review" in summary
    # The checklist is included exactly as rendered
    assert summary.endswith(render_checklist(URL, None))
    assert render_checklist(URL, None) in review.to_text(width=40)


@pytest.mark.parametrize('license_name,suggestion', [
    ('Apache License 2.0', 'use `Apache-2.0` instead'),
    ('Apache License, Version 2.0', 'use `Apache-2.0` instead'),
    ('apache-2.0', 'use `Apache-2.0` instead'),
    ('GPLv3', 'use `GPL-3.0-only` or `GPL-3.0-or-later` instead'),
    ('Some Custom License', None),
])
def test_render_spdx_suggestion(tmp_path, license_name, suggestion):
    _write_package(tmp_path, 'foo', license_name)

    result = render_checklist(URL, scan_source(tmp_path, 'abc'))

    if suggestion:
        assert (
            f'  - {license_name}: not an SPDX identifier, {suggestion}'
        ) in result
    else:
        assert f'  - {license_name}: not recognized, please verify' in result
