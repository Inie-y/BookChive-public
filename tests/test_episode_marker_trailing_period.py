"""A period after the episode number ("Sample 16.") must not hide the episode from merge suggestions."""
import pytest

from core.merge_suggestions import suggestion_signal


@pytest.mark.parametrize('title', ['Sample 16.', 'Sample 16. ', 'Sample 16'])
def test_numbered_title_with_trailing_period_is_an_episode(title):
    assert suggestion_signal({'title': title}) == 'title-marker'


def test_period_without_a_number_is_not_an_episode():
    assert suggestion_signal({'title': '그날의 기록.'}) == ''
