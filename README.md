
# Automated Content Publisher

A Python script that publishes content to Telegram channels on a schedule and updates website data via FTP.

## How It Works

1. You edit JSON files on Google Drive (quotes, announcements, weekly posts, schedule).
2. GitHub Actions checks the files via direct links every 30 minutes.
3. The `publish.py` script determines what needs to be published at the current time.
4. Content is sent to Telegram channels and the `site-data.json` file is simultaneously updated on the FTP hosting.
5. Your website reads `site-data.json` and displays the current information.

## Repository Structure

```
.github/
  workflows/
    publish.yml        # Automatic run configuration
scripts/
  publish.py           # Main publishing script
state.json             # Service state file (created automatically)
README.md              # This file
```

## Files on Google Drive

You need to create 4 JSON files on Google Drive and make them available via direct links:

| File | Purpose |
|------|---------|
| `schedule.json` | Publishing schedule (timezone, times, enable/disable blocks) |
| `quotes.json` | Array of quotes (one is randomly selected per day) |
| `announcements.json` | Array of announcements (all published at once) |
| `weekly.json` | Weekly posts by day of the week and time |

## GitHub Setup

### 1. Secrets (Settings → Secrets and variables → Actions)

Add the following secrets:

| Secret Name | What to Enter |
|-------------|---------------|
| `TELEGRAM_BOT_TOKEN` | Your Telegram bot token from @BotFather |
| `TELEGRAM_CHAT_ID` | ID of the first Telegram channel/chat |
| `TELEGRAM_CHAT_ID_2` | ID of the second Telegram channel/chat (optional) |
| `FTP_HOST` | Address of your hosting FTP server |
| `FTP_USER` | FTP login |
| `FTP_PASSWORD` | FTP password |
| `FTP_DIR` | FTP folder where to upload `site-data.json` |
| `SOURCE_QUOTES_URL` | Direct link to `quotes.json` on Google Drive |
| `SOURCE_ANNOUNCEMENTS_URL` | Direct link to `announcements.json` on Google Drive |
| `SOURCE_WEEKLY_URL` | Direct link to `weekly.json` on Google Drive |
| `SCHEDULE_URL` | Direct link to `schedule.json` on Google Drive |

**Google Drive direct link format:**
```
https://drive.google.com/uc?export=download&id=YOUR_FILE_ID
```

**Important:** all files on Google Drive must have access set to **"Anyone with the link"** (role "Viewer").

### 2. Workflow Permissions

Go to **Settings → Actions → General** and in the **Workflow permissions** section select:
- ✅ **Read and write permissions**

Without this, the `Commit state` step will not be able to save the `state.json` file.

## JSON File Formats

### schedule.json
```json
{
  "timezone": "Europe/Moscow",
  "quotes": {
    "enabled": true,
    "times": ["10:00"]
  },
  "announcements": {
    "enabled": true,
    "times": ["12:00", "18:00"]
  },
  "weekly": {
    "enabled": true
  }
}
```

### quotes.json
```json
[
  "First quote...",
  "Second quote...",
  "Third quote..."
]
```

### announcements.json
```json
[
  "Announcement text 1",
  "Announcement text 2"
]
```
An empty array `[]` means the announcements block on the website should be cleared.

### weekly.json
```json
{
  "monday": [
    {"time": "09:00", "text": "Monday morning text"},
    {"time": "17:00", "text": "Monday evening text"}
  ],
  "tuesday": [...],
  "wednesday": [...],
  "thursday": [...],
  "friday": [...],
  "saturday": [...],
  "sunday": [...]
}
```

## Publishing Logic

- The script runs every 30 minutes (cron `*/30 * * * *`).
- On each run, it checks the current time in the specified timezone.
- If the time falls within a ±55 minute window of a scheduled slot and there is no record for this day/time in `state.json` yet — the content is published.
- **Quotes:** one random quote is selected per day and used in all slots of that day. A new one is selected the next day.
- **Announcements:** synchronized with the website on every run. Sent to Telegram only at scheduled slots.
- **Weekly posts:** taken by day of the week and time.

## site-data.json File on the Website

The script creates/updates a `site-data.json` file on the FTP with the following structure:
```json
{
  "quote": "Current quote of the day",
  "announcements": ["Announcement 1", "Announcement 2"],
  "weekly": "Text of the current weekly post"
}
```

Your PHP script on the website should read this file and display the data.

## Manual Run

To test the workflow without waiting for cron:
1. Go to the **Actions** tab in the repository.
2. Select the **Publish scheduled content** workflow.
3. Click **Run workflow → Run workflow**.
4. The logs will show what was published and uploaded.

## Local HTML Editor

A local HTML file (not part of the repository) is used for convenient editing of JSON files from a phone. It allows you to:
- Load existing JSON or text files.
- Edit data in user-friendly fields without working with code.
- Mass-change time or text for all days of the week.
- Export ready JSON files for uploading to Google Drive.

## Useful Links

- [Telegram Bot API](https://core.telegram.org/bots/api)
- [Google Drive — Direct File Links](https://sites.google.com/site/gdocs2direct/)
- [GitHub Actions — Documentation](https://docs.github.com/en/actions)
```
