# Copyright 2024 Open Source Robotics Foundation, Inc.
# Licensed under the Apache License, Version 2.0

import argparse
from pathlib import Path
from typing import List
from typing import Optional
from typing import Tuple
from unittest.mock import Mock
from unittest.mock import patch

from colcon_core.command import CommandContext
from colcon_core.plugin_system import satisfies_version
import pytest
from rosdistro_reviewer.element_analyzer import ElementAnalyzerExtensionPoint
from rosdistro_reviewer.review import Annotation
from rosdistro_reviewer.review import Criterion
from rosdistro_reviewer.review import loads_review
from rosdistro_reviewer.review import Recommendation
from rosdistro_reviewer.review import Review
from rosdistro_reviewer.submitter import ReviewSubmitterExtensionPoint
from rosdistro_reviewer.verb.review import ReviewVerb


class NoopAnalyzer(ElementAnalyzerExtensionPoint):

    def __init__(self):  # noqa: D107
        super().__init__()
        satisfies_version(
            ElementAnalyzerExtensionPoint.EXTENSION_POINT_VERSION, '^1.0')

    def analyze(  # noqa: D102
        self,
        path: Path,
        target_ref: Optional[str] = None,
        head_ref: Optional[str] = None,
    ) -> Tuple[Optional[List[Criterion]], Optional[List[Annotation]]]:
        return None, None


class NoopSubmitter(ReviewSubmitterExtensionPoint):

    def __init__(self):  # noqa: D107
        super().__init__()
        satisfies_version(
            ReviewSubmitterExtensionPoint.EXTENSION_POINT_VERSION, '^1.0')

    def submit(self, args, review) -> None:  # noqa: D102
        pass


@pytest.fixture(scope='module', autouse=True)
def patch_get_element_analyzer_extensions():
    with patch(
        'rosdistro_reviewer.element_analyzer.get_element_analyzer_extensions',
        return_value={'noop': NoopAnalyzer()},
    ) as get_element_analyzer_extensions:
        yield get_element_analyzer_extensions


@pytest.fixture(scope='module', autouse=True)
def patch_get_review_submitter_extensions():
    with patch(
        'rosdistro_reviewer.submitter.get_review_submitter_extensions',
        return_value={'noop': NoopSubmitter()},
    ) as get_review_submitter_extensions:
        yield get_review_submitter_extensions


def test_verb_review(empty_repo):
    extension = ReviewVerb()
    extension.add_arguments(parser=Mock())

    context = CommandContext(
        command_name='rosdistro-reviewer',
        args=Mock())
    context.args.head_ref = None
    context.args.target_ref = None

    with patch(
        'rosdistro_reviewer.verb.review.Path.cwd',
        return_value=Path(empty_repo.working_tree_dir),
    ):
        assert 0 == extension.main(context=context)


def test_verb_review_no_repo(tmp_path):
    extension = ReviewVerb()
    extension.add_arguments(parser=Mock())

    context = CommandContext(
        command_name='rosdistro-reviewer',
        args=Mock())

    with patch(
        'rosdistro_reviewer.verb.review.Path.cwd',
        return_value=tmp_path,
    ):
        with pytest.raises(RuntimeError):
            extension.main(context=context)


@pytest.mark.parametrize('recommendation,expected_exit_code', [
    (Recommendation.CRITICAL, 1),
    (Recommendation.DISAPPROVE, 0),
    (Recommendation.NEUTRAL, 0),
    (Recommendation.APPROVE, 0),
], ids=['CRITICAL', 'DISAPPROVE', 'NEUTRAL', 'APPROVE'])
def test_verb_review_return_codes(
    empty_repo, recommendation, expected_exit_code,
) -> None:
    extension = ReviewVerb()
    extension.add_arguments(parser=Mock())

    context = CommandContext(
        command_name='rosdistro-reviewer',
        args=Mock())
    context.args.head_ref = None
    context.args.target_ref = None

    review = Review()
    review.elements['dummy'] = [Criterion(recommendation, 'dummy reason')]

    with patch(
        'rosdistro_reviewer.verb.review.Path.cwd',
        return_value=Path(empty_repo.working_tree_dir),
    ), patch(
        'rosdistro_reviewer.verb.review.analyze',
        return_value=review,
    ):
        assert expected_exit_code == extension.main(context=context)


def test_verb_review_reftable(empty_repo_reftable):
    extension = ReviewVerb()
    extension.add_arguments(parser=Mock())

    context = CommandContext(
        command_name='rosdistro-reviewer',
        args=Mock())

    with patch(
        'rosdistro_reviewer.verb.review.Path.cwd',
        return_value=Path(empty_repo_reftable.working_tree_dir),
    ):
        with pytest.raises(RuntimeError) as e:
            extension.main(context=context)
        assert 'reftable reference storage format' in str(e.value)


def test_verb_review_output_and_input_json(empty_repo, tmp_path) -> None:
    parser = argparse.ArgumentParser()
    extension = ReviewVerb()
    extension.add_arguments(parser=parser)

    review_file = tmp_path / 'nested' / 'review.json'
    review = Review(head_ref='0123456789012345678901234567890123456789')
    review.elements['rosdep'] = [
        Criterion(Recommendation.CRITICAL, 'Bad key'),
    ]
    review.annotations.append(
        Annotation('rosdep/base.yaml', range(2, 3), 'Fix key'))

    analyze_context = CommandContext(
        command_name='rosdistro-reviewer',
        args=parser.parse_args([
            '--target-ref', 'HEAD~1',
            '--head-ref', 'HEAD',
            '--output-json', str(review_file),
        ]))

    with patch(
        'rosdistro_reviewer.verb.review.Path.cwd',
        autospec=True,
        return_value=Path(empty_repo.working_tree_dir),
    ), patch(
        'rosdistro_reviewer.verb.review.analyze',
        autospec=True,
        return_value=review,
    ):
        assert 1 == extension.main(context=analyze_context)

    loaded = loads_review(review_file.read_text(encoding='utf-8'))
    assert loaded is not None
    assert loaded.elements == review.elements

    submit_context = CommandContext(
        command_name='rosdistro-reviewer',
        args=parser.parse_args([
            '--input-json', str(review_file),
        ]))

    with patch(
        'rosdistro_reviewer.verb.review.submit_review',
        autospec=True,
    ) as mock_submit, patch(
        'rosdistro_reviewer.verb.review._find_repo_root',
        autospec=True,
    ) as mock_find_root:
        assert 0 == extension.main(context=submit_context)
        mock_find_root.assert_not_called()
        mock_submit.assert_called_once()
        submitted_review = mock_submit.call_args[0][1]
        assert submitted_review.elements == review.elements
        assert submitted_review.annotations == review.annotations
