# Sources and licenses of the sample data

Everything in this folder is either in the public domain, under a Creative Commons license that allows redistribution
with attribution, or written for this repository. Nothing here was taken from a private library. Each file keeps its
source link in its own header (`source:`).

| Sample | Files | Source | License |
|---|---|---|---|
| **A Scandal in Bohemia**, **The Red-Headed League**, **A Case of Identity** (Arthur Conan Doyle, first published in *The Strand Magazine*, 1891; collected in *The Adventures of Sherlock Holmes*, 1892) | `raw/manual_0cc6d490474b83ed.txt`, `raw/manual_c6995ac5f28641e1.txt`, `raw/manual_003d325b4dca0fb5.txt` | [Standard Ebooks: The Adventures of Sherlock Holmes](https://standardebooks.org/ebooks/arthur-conan-doyle/the-adventures-of-sherlock-holmes) | Public domain (Doyle died in 1930). Standard Ebooks releases its own production work under CC0 ([their uncopyright page](https://standardebooks.org/ebooks/arthur-conan-doyle/the-adventures-of-sherlock-holmes#uncopyright)) |
| **NSW DCCEEW researchers discover critically endangered Leadbeater's possum in Kosciuszko National Park, Australia** (Wikinews, 3 June 2025) | `raw/web_nsw_dcceew_researchers_discover__d0b6afc7.txt` | [Wikinews](https://en.wikinews.org/wiki/NSW_DCCEEW_researchers_discover_critically_endangered_Leadbeater's_possum_in_Kosciuszko_National_Park,_Australia); first written by the Wikinews user *Wikiwide* and other Wikinews contributors | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The article text is unchanged except that the page's navigation and the picture were left out; the source list is kept |
| **Apollo 11: landing and first step on the Moon** (a thread) | `raw/tw_1000000000000000001.thread.txt` | The air-to-ground lines are taken from the Apollo 11 transcript in the [NASA Apollo Lunar Surface Journal](https://www.nasa.gov/history/alsj/a11/a11.landing.html) ([first step](https://www.nasa.gov/history/alsj/a11/a11.step.html)). Only the transcript lines are used, not the Journal's commentary | The NASA transcript is a work of the U.S. government (public domain). The one-line introduction and closing line, the mission-clock timestamps (counted from the 13:32:00 UTC liftoff) and the handle `apollo11_sample` were written for this repository (MIT). It is **not** a real X / Twitter account and no real post is reproduced |
| Highlights, notes, ratings, comments and the series record | `overrides/*.json`, `series/custom_sample-sherlock-holmes.json` | Written for this repository | MIT, like the rest of the code |

## How the files were made

The texts were prepared with BookChive itself and then checked by hand. The Wikinews raw file was cleaned of page navigation and
related-article links; the thread's tweets were written as one transcript line per post.

## Adding to or replacing a sample

Only add material you are sure may be redistributed: the public domain, a license that allows it (CC BY, CC0), or text you
wrote. Do not add copyrighted novels, news articles, fan fiction, or posts from real social-media accounts, and do not add
anything from your own library. Record the source and the license in the table above.
