# Fix: the Hanuman kids video reused the old Hinduism clips

## Why it happened
This repo is built to give YOUR OWN clips top priority: every video clip or
picture committed under `data/user-images/` **takes over every planned visual**,
in filename order, whatever the topic is. The 33 files you uploaded there
(001.mp4 - 033.mp4, your old Hinduism stock clips) were therefore used again
for the Hanuman story. The AI paintings / stock footage planned for the story
were never fetched.

## What this patch changes
1. `pipeline/visuals.py`
   - New config switch: `visuals.user_images` (default `true`, so the original
     behaviour survives everywhere else).
   - When it is `false`, the clips in `data/user-images/` are ignored and the
     pipeline plans topic-matched visuals itself:
     AI storybook paintings (~45%), Pexels/Pixabay stock video (~45%),
     real artworks from Wikimedia Commons (~10%).
2. `config.yaml`
   - `visuals.user_images: false` is set for this kids channel.
   - Your clips are NOT deleted - they stay in `data/user-images/` untouched,
     for any future video where you want to use them again (flip the switch
     back to `true` for that).

## How to upload (2 files)
1. Open https://github.com/DrSreepati/Dr.Sreepati_Local_Footage
2. Press `.` (dot) on the repo page to open the web editor,
   OR: click `pipeline` folder -> `visuals.py` -> pencil icon (Edit).
3. Replace the whole file content with the `pipeline/visuals.py` from this zip
   (select all, paste). Commit: "ignore user-images for kids visuals".
4. Do the same for `config.yaml` in the repo root (replace whole file with the
   `config.yaml` from this zip). Commit: "config: user_images false".
   (Two commits or one - either is fine; the web editor only edits one file
   at a time.)

## IMPORTANT before the next run
With the old clips switched off, the pipeline must FETCH/GENERATE every shot.
That needs these repo Secrets (Settings -> Secrets and variables -> Actions):
- `CF_ACCOUNT_ID` + `CF_API_TOKEN`  -> AI storybook paintings (Cloudflare Workers AI, free)
- `PEXELS_API_KEY`                  -> stock video
- `PIXABAY_API_KEY`                 -> stock video
Without them most shots fall back to Wikimedia paintings and dark gradient
placeholders, which looks much worse. With them you get the intended mix:
painted story scenes + real sunrise/forest/temple atmosphere.

## After uploading
Run "Produce video" once more (Run workflow, defaults). In the finished video
expect: painted Hanuman scenes, sunrise and sky stock shots - not your old
Hinduism clips. Check the issue description "Image credits": AI paintings and
stock clips are not listed there, so few credits is normal now.


Local_Footage_user-images-off_fix.zip কার্ড থেকে নামিয়ে রিপোতে আপলোড করুন, মাত্র ২টা ফাইল:
pipeline/visuals.py - নতুন সুইচ: visuals.user_images (কোড যাচাই করা: GitHub-এর ফাইলের হ্যাশের সঙ্গে হুবুহু মিলিয়ে, তারপর প্যাচ বসানো, syntax টেস্ট পাস)
config.yaml - এই কিডস চ্যানেলের জন্য user_images: false সেট করা
এতে আপনার পুরনো ক্লিপগুলো মুছে ফেলা হবে না, শুধু উপেক্ষা করা হবে। ভবিষ্যতে কখনো নিজের ফুটেজ দিয়ে ভিডিও বানাতে চাইলে config-এ true করে দিলেই আবার আগের মতো কাজ করবে।
আপলোড: আগের মতোই, রিপো খুলে কীবোর্ডে . (ডট) চাপলে ওয়েব এডিটর খোলে, অথবা একে একে pipeline/visuals.py আর config.yaml খুলে পুরো কনটেন্ট মুছে নতুনটা পেস্ট করে কমিট করুন।
