{style}

Write the outline for this video. All content fields (hook, movements, turn,
ending, final_line) are written in BANGLA, in language a 6-12 year old follows.

Title: {title}
Thesis: {thesis}
Story spine: {story}
Concepts: {concepts}

FACTS (from Wikipedia; the only source for historical or festival claims):
---
{facts}
---

Gita verses you may use (you may only cite these markers, max {max_quotes} - and
only if the verse truly fits a child's story):
{candidates}

Structure (about {target_words} words total when written out):
1. Hook (40-80 words): open inside the story's most magical or wonderful
   moment. No "এই ভিডিওতে".
2. Four movements. Each has: the point it makes, a concrete scene of the
   story, and the feeling or teaching it carries. The movements must deepen:
   প্রথমে দৃশ্য ও বিস্ময়, তারপর ছোট্ট সমস্যা, তারপর শিক্ষা বা সাহায্য,
   তারপর সমাধান। A verse marker is optional and rare.
3. Turn: the moment the child watching understands the lesson.
4. Ending (60-100 words): the gentle moral in one or two lines, and a final
   line that makes the child smile or think. No "সাবস্ক্রাইব করো"।

Return JSON:
{{"hook": "...", "movements": [{{"point": "...", "scene": "...", "idea": "...", "verse": "[[BGx.y]] or null"}}],
"turn": "...", "ending": "...", "final_line": "..."}}
