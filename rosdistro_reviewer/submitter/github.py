# Copyright 2024 Open Source Robotics Foundation, Inc.
# Licensed under the Apache License, Version 2.0

import json
import logging
import os
from typing import Any
from typing import Dict

from colcon_core.environment_variable import EnvironmentVariable
from colcon_core.logging import colcon_logger
from colcon_core.logging import get_effective_console_level
from colcon_core.plugin_system import satisfies_version
from rosdistro_reviewer.review import Annotation
from rosdistro_reviewer.review import Recommendation
from rosdistro_reviewer.review import Review
from rosdistro_reviewer.submitter import ReviewSubmitterExtensionPoint

"""Environment variable for the GitHub authentication token"""
GITHUB_TOKEN_ENVIRONMENT_VARIABLE = EnvironmentVariable(
    'GITHUB_TOKEN', 'Authentication token secret for GitHub')

# Marks the comment that carries the new package checklists
CHECKLIST_MARKER = '<!-- rosdistro-reviewer: checklists -->'

INTRODUCTION = """Thanks for sending a pull request to ROS distro!<br><br>

This is an automated tool that helps check your pull request for correctness.
This tool checks a number of attributes associated with your ROS package and generates a report that helps our reviewers merge your pull request in a timely fashion. Here are a few things to consider when sending adding or updating a package to ROS Distro.
ROS Distro includes a very helpful [CONTRIBUTING.md](https://github.com/ros/rosdistro/blob/master/CONTRIBUTING.md) file that we recommend reading if it is your first time submitting a package.
Please also read the [ROS Distro review guidelines](https://github.com/ros/rosdistro/blob/master/REVIEW_GUIDELINES.md) which summarizes this release process.

# ROS Distro Considerations
* ROS Distributions are created using [REP-134 Standards Track](https://ros.org/reps/rep-0143.html) as a guide.
* Your package name should comply to [REP-144 ROS Package Naming](https://www.ros.org/reps/rep-0144.html)
* Your package must build for all platforms and architectures on the ROS buildfarm. See [REP-2000 ROS Releases and Supported Platforms](https://www.ros.org/reps/rep-2000.html) for all supported platforms for your ROS Distro.
* Your package must contain an [OSI approved license](https://opensource.org/licenses). Your `package.xml` file must also include that license in a machine readable format. See [REP-149 Package Manifest Format Three Specification](https://ros.org/reps/rep-0149.html#license-multiple-but-at-least-one) for additional details.
* A publicly available, open source, repository for your ROS package.
* While not required, we recommend that you create an account for ROS Discourse and subscribe to the [appropriate release topic](https://discourse.ros.org/c/release/16).
* If you would like, you may join our [Zulip Server](https://openrobotics.zulipchat.com/) and ask questions in the `Infrastructure General` channel.

# Package Considerations

Having your package included in a ROS Distro is a badge of quality, and we recommend that package developers strive to create packages of the highest quality. We recommend package developers review the following resources before submitting their package.

* [REP-2004 Package Quality Declaration](https://www.ros.org/reps/rep-2004.html)-- The ROS 2 TSC has created a quality rating system for ROS packages. These ratings should serve as a guide for package developers. We recommend package developers achieve a quality level of three or higher.
* Documentation -- it is recommended that ROS packages include an extensive [README.md file, and API level documentation using the Sphinx documentation system](https://docs.ros.org/en/rolling/How-To-Guides/Documenting-a-ROS-2-Package.html).
* Maintainer Responsibilities -- the ROS 2 documentation includes a guide to [ROS package maintainer responsibilities](https://docs.ros.org/en/rolling/How-To-Guides/Core-maintainer-guide.html) that summarizes your responsibilities as an open source maintainer. While we do not enforce these requirements on package maintainers they should be considered best practices.
* We recommend that your package should strive to conform to the [ROS 2 Developer Guide](https://docs.ros.org/en/rolling/The-ROS2-Project/Contributing/Developer-Guide.html) and the [ROS 2 Style Guide](https://docs.ros.org/en/rolling/The-ROS2-Project/Contributing/Code-Style-Language-Versions.html).

# Need Help?

Please post your questions to [Robotics Stack Exchange](https://docs.ros.org/) or refer to the `Infrastructure General` channel on our [Zulip server](https://openrobotics.zulipchat.com/)."""  # noqa: E501


class GitHubSubmitter(ReviewSubmitterExtensionPoint):
    """Submit reviews to GitHub pull requests."""

    def __init__(self):  # noqa: D107
        super().__init__()
        satisfies_version(
            ReviewSubmitterExtensionPoint.EXTENSION_POINT_VERSION, '^1.0')

    def add_arguments(self, *, parser) -> None:  # noqa: D102
        parser.add_argument('--github-pull-request', required=False,
                            metavar='GH_ORG/GH_REPO#PR_ID',
                            help='GitHub pull request to submit this code '
                                 'review to')

    def submit(self, args, review) -> None:  # noqa: D102
        pull_request = getattr(args, 'github_pull_request', None)
        if pull_request is None:
            return None

        try:
            repo_id, pr_id_str = pull_request.rsplit('#', 1)
            pr_id = int(pr_id_str)
        except ValueError as exc:
            raise ValueError('Invalid pull request reference') from exc

        return self._submit(repo_id, pr_id, review)

    def _submit(self, repo_id: str, pr_id: int, review: Review):
        from github import Auth
        from github import Github
        from github.PullRequest import ReviewComment

        log_level = get_effective_console_level(colcon_logger)
        logging.getLogger('urllib3.connectionpool').setLevel(log_level)

        token = os.environ.get(GITHUB_TOKEN_ENVIRONMENT_VARIABLE.name)
        auth = Auth.Token(token) if token else None

        RECOMMENDATION_EVENTS = {
            Recommendation.CRITICAL: 'REQUEST_CHANGES',
            Recommendation.DISAPPROVE: 'REQUEST_CHANGES',
            Recommendation.NEUTRAL: 'COMMENT',
            Recommendation.APPROVE: 'APPROVE',
        }

        def _annotation_to_comment(
            annotation: Annotation,
        ) -> ReviewComment:
            if annotation.lines.stop == annotation.lines.start + 1:
                return ReviewComment(
                    path=annotation.file,
                    body=annotation.message,
                    line=annotation.lines.start,
                    side='RIGHT')
            else:
                return ReviewComment(
                    path=annotation.file,
                    body=annotation.message,
                    line=annotation.lines.stop - 1,
                    side='RIGHT',
                    start_line=annotation.lines.start,
                    start_side='RIGHT')

        comments = list(map(_annotation_to_comment, review.annotations))

        github = Github(auth=auth) if auth else Github()
        repo = github.get_repo(repo_id)
        pr = repo.get_pull(pr_id)

        # Check if we've already posted a review for this PR
        latest_review = None
        for r in pr.get_reviews():
            if r.user.login == 'github-actions[bot]':
                latest_review = r

        create_review_args: Dict[str, Any] = {}
        if review.head_ref:
            create_review_args['commit'] = repo.get_commit(review.head_ref)

        # Checklists are long, so they go in a comment of their own
        message = review.summarize(checklists=False)
        recommendation = review.recommendation

        if latest_review is None:
            author_association = None
            event_path = os.environ.get('GITHUB_EVENT_PATH')
            if event_path and os.path.exists(event_path):
                try:
                    with open(event_path, 'r', encoding='utf-8') as f:
                        event_data = json.load(f)
                except (json.JSONDecodeError, OSError) as e:
                    colcon_logger.warning(
                        'Failed to read author_association from '
                        f'GITHUB_EVENT_PATH: {e}')
                else:
                    pull_request = event_data.get('pull_request') or {}
                    author_association = pull_request.get('author_association')

            if author_association not in (
                'MEMBER', 'OWNER', 'COLLABORATOR', 'CONTRIBUTOR',
            ):
                open_attr = (
                    '' if author_association == 'CONTRIBUTOR' else ' open'
                )
                message = (
                    f'<details{open_attr}>\n'
                    '<summary>Introduction</summary>\n'
                    f'<br>{INTRODUCTION}\n'
                    '</details>\n\n---\n\n'
                ) + message

        pr.create_review(
            body=message,
            event=RECOMMENDATION_EVENTS[recommendation],
            comments=comments,
            **create_review_args)

        if (
            latest_review is not None and
            latest_review.state in ('CHANGES_REQUESTED', 'APPROVED') and
            recommendation == Recommendation.NEUTRAL
        ):
            try:
                # A 'COMMENT' review on GitHub doesn't change the approval
                # state from the previous review, so if we're transitioning
                # from APPROVE or CHANGES_REQUESTED to COMMENT, we need to
                # explicitly dismiss the previous review so the state is
                # updated.
                latest_review.dismiss('Previous automated review is stale')
            except Exception as e:  # noqa: B902
                raise RuntimeError(
                    'Failed to dismiss previously posted review') from e

        checklists = review.checklists()
        if checklists:
            _post_checklists(pr, checklists)


def _post_checklists(pr, checklists: str) -> None:
    body = f'{CHECKLIST_MARKER}\n{checklists}'
    for comment in pr.get_issue_comments():
        if (
            comment.user.login == 'github-actions[bot]' and
            comment.body.startswith(CHECKLIST_MARKER)
        ):
            # Edit the earlier comment rather than adding another one
            if comment.body != body:
                comment.edit(body)
            return
    pr.create_issue_comment(body)
