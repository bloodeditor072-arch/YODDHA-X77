from yoddha.trend_filter import classify_topic, filter_story_topics


def test_sad_and_tearjerking_topics_are_classified_as_emotional():
    for title in (
        "Sad mother and child story",
        "Heartbreaking family separation",
        "आमाको त्याग र बलिदान",
        "गरिबी र संघर्षको कथा",
        "बिछोडपछि पुनर्मिलन",
    ):
        assert classify_topic(title) == "emotional"


def test_unrelated_trends_are_not_selected_as_story_topics():
    assert classify_topic("Nepal cricket vs India") is None
    assert filter_story_topics([{"title": "Weather forecast"}, {"title": "Sad family story"}]) == [
        {"title": "Sad family story", "story_style": "emotional"}
    ]
