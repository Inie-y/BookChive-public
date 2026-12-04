from core.body_blocks import text_to_blocks
from mobile_reader import _parse_tweet_block


def test_every_picture_of_a_long_post_is_kept():
    lines = ['title', *(f'[image: images/{i}.webp]' for i in range(10))]
    chapter = _parse_tweet_block(lines, 0)
    gallery = next(block for block in text_to_blocks(chapter.body) if block['type'] == 'gallery')
    assert len(gallery['urls']) == 10
