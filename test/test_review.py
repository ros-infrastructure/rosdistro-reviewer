# Copyright 2024 Open Source Robotics Foundation, Inc.
# Licensed under the Apache License, Version 2.0

import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest
from rosdistro_reviewer.review import _should_use_color
from rosdistro_reviewer.review import Annotation
from rosdistro_reviewer.review import Criterion
from rosdistro_reviewer.review import dumps_review
from rosdistro_reviewer.review import loads_review
from rosdistro_reviewer.review import Recommendation
from rosdistro_reviewer.review import Review


def test_should_use_color() -> None:
    with patch.dict(os.environ, {'NO_COLOR': '1'}, clear=True):
        assert not _should_use_color()

    with patch.dict(os.environ, {'FORCE_COLOR': '1'}, clear=True):
        assert _should_use_color()

    with patch.dict(
        os.environ,
        {'NO_COLOR': '1', 'FORCE_COLOR': '1'},
        clear=True,
    ):
        assert not _should_use_color()

    with patch.dict(os.environ, {'TERM': 'dumb'}, clear=True):
        assert not _should_use_color()

    with patch.dict(os.environ, {}, clear=True):
        with patch('sys.stdout') as mock_stdout:
            mock_stdout.isatty.return_value = True
            assert _should_use_color()

            mock_stdout.isatty.return_value = False
            assert not _should_use_color()

            del mock_stdout.isatty
            assert not _should_use_color()


@pytest.mark.parametrize(('colored',), (
    (None,),
    (True,),
    (False,),
))
@patch.dict(os.environ, {'NO_COLOR': '1'})
def test_to_text(colored):
    review = Review()
    text = review.to_text(colored=colored)
    assert Recommendation.NEUTRAL.as_text() in text

    review.annotations.append(Annotation(
        file=__file__,
        lines=range(2, 3),
        message='Here is the license'))
    review.annotations.append(Annotation(
        file=__file__,
        lines=range(1, 3),
        message='Here is the whole header'))
    review.elements['foo'] = [
        Criterion(
            recommendation=Recommendation.APPROVE,
            rationale='Things look great'),
    ]

    text = review.to_text(colored=colored)
    assert 'Here is the license' in text
    assert 'Here is the whole header' in text
    assert 'foo' in text
    assert Recommendation.APPROVE.as_text(colored=colored) in text
    assert 'Things look great' in text
    assert bool(colored) == ('\033[' in text)

    review.elements['bar'] = [
        Criterion(
            recommendation=Recommendation.DISAPPROVE,
            rationale='This is a pretty long string, which should force the '
                      'line wrapping in the text formatting code to wrap it '
                      'to the bounding box width.'),
    ]
    review.annotations.append(Annotation(
        file=os.path.dirname(__file__),
        lines=range(1, 2),
        message='This annotates a file which does not exist'))

    text = review.to_text(root=Path(), colored=colored)
    assert 'annotates a file' in text
    assert 'bar' in text
    assert Recommendation.DISAPPROVE.as_text(colored=colored) in text
    assert 'wrapping' in text
    assert bool(colored) == ('\033[' in text)


def test_to_text_grouped_annotations():
    review = Review()
    review.annotations.append(Annotation(
        file=__file__,
        lines=range(1, 3),
        message='First comment on exact same block'))
    review.annotations.append(Annotation(
        file=__file__,
        lines=range(1, 3),
        message='Second comment on exact same block'))

    text = review.to_text()
    assert text.count('test_review.py') == 1
    assert 'First comment on exact same block' in text
    assert 'Second comment on exact same block' in text


def test_json_round_trip() -> None:
    assert loads_review(dumps_review(None)) is None

    review = Review(head_ref='0123456789012345678901234567890123456789')
    review.elements['rosdep'] = [
        Criterion(Recommendation.APPROVE, 'Looks good'),
        Criterion(Recommendation.CRITICAL, 'Syntax error'),
    ]
    review.annotations.append(
        Annotation('rosdep/base.yaml', range(10, 13), 'Fix indentation'))

    restored = loads_review(dumps_review(review))
    assert restored is not None
    assert restored.head_ref == review.head_ref
    assert restored.elements == review.elements
    assert restored.annotations == review.annotations
    assert restored.recommendation == Recommendation.CRITICAL


@pytest.mark.parametrize('payload', [
    'not-json',
    json.dumps([1, 2, 3]),
    json.dumps({'version': 999, 'review': None}),
    json.dumps({'version': 1}),
    json.dumps({'version': 1, 'review': 'bad'}),
    json.dumps({'version': 1, 'review': {'head_ref': ''}}),
    json.dumps({'version': 1, 'review': {'elements': []}}),
    json.dumps({'version': 1, 'review': {'elements': {'a': 'bad'}}}),
    json.dumps({
        'version': 1,
        'review': {
            'elements': {
                'a': [{'recommendation': 'BOGUS', 'rationale': 'x'}],
            },
        },
    }),
    json.dumps({
        'version': 1,
        'review': {
            'annotations': [{
                'file': 'a.yaml',
                'start_line': 5,
                'end_line': 5,
                'message': 'x',
            }],
        },
    }),
    json.dumps({
        'version': 1,
        'review': {
            'annotations': [{
                'file': 'a.yaml',
                'start_line': True,
                'end_line': 5,
                'message': 'x',
            }],
        },
    }),
])
def test_loads_review_invalid(payload: str) -> None:
    with pytest.raises(ValueError):
        loads_review(payload)
