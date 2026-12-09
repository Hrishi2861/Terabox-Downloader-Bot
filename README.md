This is a Telegram Bot written in Python for Downloading Videos From Terabox.

## Free tier and premium

Free users get separate daily allowances that reset at **12:00 AM IST**:

- 10 single-file TeraBox downloads per day
- 10 `/random` uses per day
- 10 `/search` uses per day
- 1 folder download per day, limited to folders with at most 20 files

Folder files do not consume the 10 single-file downloads. Folders with more
than 20 files are refused for free users. A folder counts against the daily
allowance only when at least one file is delivered.

Only successful results are counted. Failed downloads are refunded, and
invalid links or searches with no results never use an allowance. The owner
bypasses every limit.

Two plans unlock unlimited downloads, folders, `/random` and `/search`:

| Plan | Price | Duration | Dump channel |
| --- | --- | --- | --- |
| ⭐ Jet Premium | ₹59 via UPI only | 30 days | No |
| 💾 Permanent Dump Access | ₹250 or 2.75 USDT | Permanent | Yes |

Payments are verified manually. Send the payment screenshot to
[@rtx5069](https://t.me/rtx5069).

## Bot commands

The bot replies only in private chat. All commands and features work in PM;
groups are ignored completely, except `/user_info` in the premium audit chat.

- `/subscribe` or `/plans` shows the premium plans and payment buttons.
- `/mystatus` shows your current plan, remaining free uses and reset time.
- `/ping` replies with the bot's round-trip latency. Available to everyone.
- `/random` sends a random indexed file.
- `/search <keyword> [keyword] [keyword]` lists indexed filenames containing
  all supplied keywords. Search accepts one to three keywords and displays five
  results per page. Inactive search menus expire after 60 seconds.
- `/dump` displays the available payment methods for permanent dump-channel
  access and sends the selected payment QR.
- `/user_settings` opens user settings with a `Language/भाषा` button and
  shows the current plan (`🆓 Free`, `⭐ Paid` with days remaining, or
  `💾 Dump Member`).
  It supports 18 languages, each shown in its own native script
  (English, हिन्दी, मराठी, বাংলা, தமிழ், తెలుగు, ಕನ್ನಡ, മലയാളം, اردو,
  ਪੰਜਾਬੀ, ગુજરાતી, Español, Français, Deutsch, Italiano, 日本語, 한국어,
  中文). The chosen language is
  saved per user and confirmed with a button in that language.
- `/user_settings` also offers **🖼️ Thumbnail** and **📥 Leech Destination**
  options (with `← Back` navigation in every sub-menu) and a **❌ Close**
  button that deletes the settings menu along with the `/user_settings`
  command message:
  - **Thumbnail:** send a photo to set a custom video thumbnail. It is
    normalized to a small JPEG and applied to uploaded videos (including
    every part of split uploads). Remove restores auto-generated thumbs.
  - **Leech Destination:** send a `-100…` channel/group ID. The bot must
    be an admin there and the user must also be an admin of that chat.
    Videos are always uploaded to `DUMP_CHAT_ID` first, then copied to the
    chosen destination. Copies to a custom destination are permanent —
    the 10-minute auto-delete only applies when no destination is set.
    If the copy fails at upload time, the video is sent to the user's chat
    instead with an error note.
  - **Folder Settings:** choose how folder links are delivered. **📄 Single
    files** (the default) sends every file separately; **🗜️ Zipped** packs
    the folder into an archive. The choice is saved per user.
- Media delivered to a user's private chat is sent with a **spoiler**, so
  the photo/video is blurred until tapped. The copy in `DUMP_CHAT_ID` and
  any custom leech destination stay unspoiled, and only the media is
  hidden — captions remain visible. Telegram renders spoilers for photos,
  videos and animations; plain documents accept the flag but clients
  usually ignore it.
- Ten minutes after a leech delivery, when the PM copies are auto-deleted,
  the bot sends a **GET NOW** prompt with the same media behind a button.
  The media is re-copied from `DUMP_CHAT_ID` (no re-download and no quota
  use), keeps the spoiler, and is available for **1 minute only**. A notice
  is sent with the re-sent media: “This file is only valid for 1min. Forward
  immediately.” (pluralised for folders). Only the most recent link has a
  working prompt; sending another link deletes it. The prompt is persisted
  in MongoDB, so it still appears if the bot restarts.
- When `LINK_LOG_ID` is set, the bot reports every Terabox link to that
  group/channel as soon as the user submits it: the entry appears immediately
  as `⏳ In progress` with a single **Open Link** button. When the download
  finishes or fails, that same message is edited with the filename, the total
  size, the type (`file`, `folder`, or `unknown` when the API never returned
  usable metadata) and a `Done: ✅ Yes` / `Done: ❌ No` status. The
  **Open in Dump** button is added when a dumped message exists (for folders,
  the first dumped file), so the finished entry has two buttons: **Open in
  Dump** and **Open Link**. The Terabox URL in each log is shown in monospace,
  so tapping it copies the link to the clipboard.
- While a link is downloading or uploading, the live status message carries a
  red **❌ Cancel** button. Pressing it stops the aria2 download or aborts the
  Telegram upload, removes partial files, refunds the daily quota slot and
  sends a cancellation notice.
- Folder links first show a menu with **Select files**, **Download all** and
  **Cancel**. *Select files* lists 10 files per page with ✓/✗ toggles, blue
  previous/next arrows, side-by-side **Select all** / **Deselect all** buttons,
  a green **Download now** button and a red **Close** button. Only the chosen
  files are downloaded (and zipped, when *Zipped* mode is active). Free users
  can choose up to 20 files from any folder, and the menu expires after 15
  minutes.
- Folder links are detected automatically. Every Terabox link is preflighted
  against the download API's `/api` endpoint: single-file links stream from
  `/download` exactly as before, while folder links are expanded and all
  downloadable files are sent. When the API reports an account breaker or
  hard hold (`breaker: true` or a long `retry_after`), the bot surfaces that
  message immediately instead of retrying. Folder files are queued in aria2 together
  (up to 8 concurrent downloads) instead of one at a time, and in *Single
  files* mode each file is sent as soon as its own download finishes. Media
  sends are spaced out and automatically retried on `FloodWait`, so large
  folders are not cut short by Telegram rate limits. Videos
  use the normal video pipeline, images are sent as photos (up to Telegram's
  10 MB photo limit; larger images are sent as documents), and everything
  else is sent as a document. Large videos are split by **byte size**, not by
  duration: each part stays under the 1.95 GB bot upload limit, or under the
  3.95 GB limit when `USER_SESSION_STRING` is configured. In *Zipped* mode the
  same parallel downloads are archived with the `zip` binary (falling back to
  `7z` and then Python's `zipfile`), split into numbered volumes when the
  archive exceeds the upload limit.
- Pending setting inputs expire after 5 minutes and can be aborted with
  `/cancel`.

### Owner commands

Owner-only commands work in PM. The bot ignores every other group, including
the premium log chat (`PREMIUM_INFO_ID`), with one exception: the owner can
run `/user_info` there (plain or as `/user_info@YourBot`). It never accepts
links or replies to normal messages in groups.

- `/user_info` lists every premium record grouped into permanent,
  active monthly and expired-awaiting-removal, with name, username, user ID,
  DC ID, date of joining, current period start, expiry, remaining time and
  status.
- `/add USER_ID` grants a 30-day subscription. New or expired users start
  now; active users get 30 days added to their current expiry.
- `/adddump USER_ID` grants permanent dump access and unlimited bot use.
- `/remove USER_ID` deletes a premium record. Expired records are never
  removed automatically; the log chat asks the owner before removal.
- `/access` opens the maintenance switch with On/Off buttons (the active
  setting is marked with ✅). When it is Off, everyone except the owner —
  including premium and dump users — receives a maintenance notice with a
  link to the discussion group. `/random` and `/search` stay available for
  everyone in maintenance mode because they only read from MongoDB and never
  call Terabox. The setting is stored in MongoDB and survives restarts.
- `/broadcast` starts an owner-only broadcast composer. Pick an audience
  (`All users`, `Premium`, `Free`, or custom user IDs), optionally attach a
  photo or video, choose HTML or Markdown, send the message text (or caption),
  and then send the inline buttons (or press **Skip buttons**). Each composer
  step is posted as a new message and the previous step is deleted, so the
  chat only shows the current step. A preview is shown before anything is
  sent, with controls to edit the text, edit the media, edit the buttons,
  change the audience, send, or cancel. Sending runs in the background with
  live progress and a final sent/blocked/failed summary. Each run is stored in
  the `broadcasts` collection for auditing, and users who blocked the bot are
  skipped on later runs. The link-log chat also receives a broadcast audit
  message with **Sent**, **Blocked**, **Failed**, and **Back** buttons. Tap a
  button to list every user in that category with their username (or name) and
  numeric ID; failed entries include the Telegram error reason.

  Photo and video broadcasts reuse the file the owner sends, so the media is
  uploaded once and then delivered to every recipient. Captions are limited to
  Telegram's 1,024-character caption limit; text-only broadcasts can use up to
  4,096 characters.

  Button syntax follows ControllerBot: one line per row, and `|` separates
  buttons in the same row (maximum 3). The button title and URL are separated
  by `—` (or `-`), and an optional colour suffix chooses the Telegram button
  colour:

  ```text
  🚀 Start Bot — https://t.me/jetterabot :: green
  ⭐ Premium — https://t.me/jetterabot?start=plans :: blue | 📢 Channel — https://t.me/jetmirror :: red
  ❌ Website — https://example.com :: default
  ```

  Accepted colours are `blue`/`primary`, `green`/`success`, `red`/`danger`,
  and `default`/`none`. Telegram supports only these button styles; arbitrary
  hex colours are not possible. If no colour is given, the button uses
  Telegram's default style (no forced colour). Up to 100
  buttons are allowed and button text must be 64 characters or fewer.

  The bot tracks every private user it sees so future broadcasts can reach
  them. On the first broadcast it also backfills users from existing premium
  and download history. The owner is excluded from the `All users` audience
  by default; use custom IDs to include the owner in a test.

When a monthly subscription ends, benefits stop immediately, the record is
kept, and the log chat receives one notification with a copy-paste
`/remove@YourBot USER_ID` command.

---

<b>Fill this Values in [config.env](config.env)</b>
- `BOT_TOKEN`: The Telegram Bot Token that you got from [@BotFather](https://t.me/BotFather). `Str`
- `TELEGRAM_API`: This is to authenticate your Telegram account for downloading Telegram files. You can get this from <https://my.telegram.org>. `Int`
- `TELEGRAM_HASH`: This is to authenticate your Telegram account for downloading Telegram files. You can get this from <https://my.telegram.org>. `Str`
- `FSUB_ID`: The Force Subscribe Channel, users will not be able to use your bot without joining the Channel. (Enter the Channel/Group ID starting with -100). `Int`
- `DUMP_CHAT_ID`: The Dump Channel, all leeched videos will be Forwared Here. (Enter the Channel/Group ID starting with -100). `Int`
- `USER_SESSION_STRING`: Pyrogram Session String For 4GB Upload, also add this var for better Uploading Speeds. `Str`
- `DOWNLOAD_API`: Base URL of your Terabox download API, e.g. `http://your-server:8000` (the bot uses `/api` to detect files/folders and `/download?url=...` for single-file streams). `Str`
- `PREMIUM_INFO_ID`: Numeric chat ID (e.g. `-1001234567890`) of the owner-only premium audit chat. It receives premium activation, renewal, removal and expiry events only. It is the only group where the bot replies, and only to the owner's `/user_info`. Leave empty to disable premium logs. `Int`
- `LINK_LOG_ID`: Numeric chat ID (e.g. `-1001234567890`) or public `@channelusername` of the group/channel that receives a log for every Terabox link. The bot must be a member with permission to post and edit there. The entry is posted as soon as the link is submitted (`⏳ In progress` with an **Open Link** button) and the same message is edited with the result plus an **Open in Dump** button when a dumped message exists. Leave empty to disable link logging. `Int` or `Str`
- `TELEGRAM_MEDIA_DELAY`: Optional. Minimum seconds between Telegram media sends/copies, defaults to `1.0`. Folder uploads retry automatically on `FloodWait` instead of marking files as failed. `Float`
- `UPLOAD_POOL_SIZE`: Optional. Media sessions opened per file upload, defaults to `8`. More sessions mean more in-flight 512 KiB parts; beyond ~8 the DC link saturates. `Int`
- `UPLOAD_WORKERS_PER_SESSION`: Optional. Concurrent parts per session, defaults to `4`. `Int`
- `UPLOAD_QUEUE_SIZE`: Optional. Upload prefetch queue depth, defaults to `pool × workers` (32 with the defaults). `Int`

---
### For farther assistance visit my support group: [**@JetMirror**](https://t.me/jetmirrorchatz).
---

## Deploy using CLI on Heroku

- Deployment instructions uploaded [**HERE**](https://gist.github.com/Hrishi2861/3f04a05b4d86241a454bd284ed1c3dee)
- Carefully copy-paste every CMD one by one. If you miss maybe your BOT will not run.

---
## Deploy on VPS
---
## Prerequisites

### 1. Installing requirements

- Clone this repo:

```
git clone https://github.com/Hrishi2861/Terabox-Downloader-Bot/ && cd Terabox-Downloader-Bot
```

- For Debian based distros

```
sudo apt install python3 python3-pip
```

Install Docker by following the [Official docker docs](https://docs.docker.com/engine/install/#server).
Or you can use the convenience script: `curl -fsSL https://get.docker.com |  bash`


- For Arch and it's derivatives:

```
sudo pacman -S docker python
```

------

### 2. Build And Run the Docker Image

Make sure you still mount the app folder and installed the docker from official documentation.

- There are two methods to build and run the docker:
  1. Using official docker commands.
  2. Using docker-compose.

------

#### Build And Run The Docker Image Using Official Docker Commands

- Start Docker daemon (SKIP if already running, mostly you don't need to do this):

```
sudo dockerd
```

- Build Docker image:

```
sudo docker build . -t terabox
```

- Run the image:

```
sudo docker run -p 80:80 -p 8080:8080 terabox
```

- To stop the running image:

```
sudo docker ps
```

```
sudo docker stop id
```

----

#### Build And Run The Docker Image Using docker-compose

**NOTE**: If you want to use ports other than 80 and 8080 change it in [docker-compose.yml](docker-compose.yml).

- Install docker compose

```
sudo apt install docker-compose
```

- Build and run Docker image:

```
sudo docker-compose up --build
```

- To stop the running image:

```
sudo docker-compose stop
```

- To run the image:

```
sudo docker-compose start
```

- To get latest log from already running image (after mounting the folder):

```
sudo docker-compose up
```
