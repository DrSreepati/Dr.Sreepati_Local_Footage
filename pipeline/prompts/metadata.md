Write the YouTube metadata for this children's video. The description is in
BANGLA; the chapter labels are in ENGLISH (they are burned on screen and the
renderer draws Latin letters only); the tags mix Bangla and English search
terms parents actually type.

Title: {title}
Thesis: {thesis}
Verses quoted: {verses}

Script:
---
{script}
---

Chapters (start times are fixed, only write the labels, 2-5 words each, simple
and friendly, IN ENGLISH):
{chapters}

Return JSON:
{{"description": "<2 short BANGLA paragraphs telling parents what the story is and what their child learns, then a blank line, then 'উদ্ধৃত শ্লোক:' with one line per verse like 'ভগবদ্গীতা ২.৪৭' (or 'প্রাসঙ্গিক শ্লোক নেই'), then a blank line, then 3-5 hashtags>",
"chapter_labels": ["<label for each chapter, same count and order, ENGLISH>"],
"tags": ["<10-15 search tags, Bangla and English mixed, child- and parent-friendly>"]}}
