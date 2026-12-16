# Copyright 2024 Open Source Robotics Foundation, Inc.
# Licensed under the Apache License, Version 2.0

import os
from pathlib import Path
from unittest.mock import patch

import pytest
from rosdistro_reviewer.review import _should_use_color
from rosdistro_reviewer.review import Annotation
from rosdistro_reviewer.review import Criterion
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


def test_to_text_suggestion():
    review = Review()
    review.annotations.append(Annotation(
        file=__file__,
        lines=range(1, 2),
        message='Replace this line',
        suggestion='# Replacement\n'))
    review.annotations.append(Annotation(
        file=__file__,
        lines=range(4, 5),
        message='Remove this line',
        suggestion=''))

    text = review.to_text(colored=False)
    assert 'Suggested change:' in text
    assert '# Replacement' in text
    assert 'Suggested change: remove these lines' in text
