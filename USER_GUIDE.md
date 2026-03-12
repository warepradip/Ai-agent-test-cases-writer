# QA Agent — User Guide

The QA Agent automatically generates test cases from your Figma designs and sends you an Excel file directly in Slack. No setup needed on your end — just message the bot.

---

## What You Need Before Starting

| What | Where to get it |
|---|---|
| Access to the Slack workspace | You're already in it |
| A Figma file URL | Open your design in Figma, copy the URL from the browser |
| Your Figma Personal Access Token | **First time only** — see below |

---

## How to Get Your Figma Personal Access Token (First Time Only)

You only need to do this once. The bot saves it for all future sessions.

1. Open [figma.com](https://www.figma.com) in your browser
2. Click your **profile picture** (top-left corner)
3. Go to **Settings**
4. Scroll down to **Personal Access Tokens**
5. Click **Generate new token**
6. Give it any name (e.g. `QA Agent`)
7. Copy the token — it starts with `figd_...`

> Keep this token safe. Never paste it in a public Slack channel — the bot provides a secure private entry method.

---

## How to Use the Bot

### Step 1 — Start a conversation

**In your personal DM with QA-Agent:**
> Type: `generate test cases`

**In any Slack channel:**
> Type: `@QA-Agent generate test cases`

The bot also understands typos and variations:
```
create test cases
genrate testcases
make test cases
write test cases
build test cases
```

---

### Step 2 — Share your Figma file URL

Open your Figma design file in the browser, copy the full URL, and paste it into Slack.

**Example:**
```
https://www.figma.com/design/8RJ9EQCFzHEu4Piml3TmYM/MM-Web-|-DEV
```

> The URL must be a design file link — not the Recents page or your profile page.

---

### Step 3 — Enter your Figma Personal Access Token (First Time Only)

If the bot has never seen you before, it will show a button:

**"Enter Token Securely"**

Click it → a private popup appears → paste your `figd_...` token → click **Submit**.

The token is saved against your Slack account. You will **never be asked again**.

---

### Step 4 — Pick a page (release version)

The bot fetches your Figma file and lists all the pages inside it. Each page is a release version.

**Example:**
```
📄 This file has multiple pages (releases):

1. v.5.5.0 | Ready for DEV
2. v.3.4.0 | Ready for DEV
3. v.3.3.0 | Preparing for DEV
4. v.3.2.1 | Under DEV
5. v.3.2.0 | RELEASED

Reply with the number to select a page.
```

Reply with just the number, e.g. `1`

---

### Step 5 — Wait for your test cases

The bot starts generating. This takes **1–3 minutes** depending on how many screens are in the page.

You'll see:
```
☕ Grab a tea and chill!
I'm generating your test cases — I'll upload the Excel when done.
```

---

### Step 6 — Download your Excel file

When done, the bot uploads an Excel file directly in the chat. It includes:

- **All Test Cases** sheet — every test case in one place
- **Per-feature sheets** — test cases grouped by screen/component
- **Summary sheet** — count by type and priority
- Colour-coded by type (Positive, Negative, Edge Case, UI, etc.)

---

## Full Conversation Example

```
You:    generate test cases

Bot:    Please share your Figma design URL.

You:    https://www.figma.com/design/8RJ9EQC.../MM-Web-|-DEV

Bot:    ✅ Figma file detected! Fetching pages...

        📄 This file has multiple pages (releases):
        1. v.5.5.0 | Ready for DEV
        2. v.3.4.0 | Ready for DEV
        3. v.3.3.0 | Preparing for DEV

        Reply with the number.

You:    1

Bot:    ✅ Page selected: v.5.5.0 | Ready for DEV
        ☕ Grab a tea and chill! Generating test cases...

Bot:    ✅ Done! Here is your test case file.
        [Excel file attached]
```

---

## What Test Cases Are Generated?

The bot generates **20–50 test cases per screen**, covering:

| Type | What it covers |
|---|---|
| Positive | Happy path — things that should work |
| Negative | Invalid inputs, wrong credentials, forbidden actions |
| Edge Case | Empty data, maximum input, boundary conditions |
| Validation | Required fields, format rules, character limits |
| UI | Button states, loading spinners, modals, toggles |
| Navigation | Flow between screens, back navigation |
| Boundary | Min/max values, numeric limits |

---

## Frequently Asked Questions

**Q: Do I need to set anything up?**
A: No. Just message the bot. The only one-time step is entering your Figma Personal Access Token.

**Q: How do I find my Figma Personal Access Token?**
A: Figma → Profile picture → Settings → Personal Access Tokens → Generate new token.

**Q: My token is saved but I generated a new one in Figma. What do I do?**
A: Just paste your new token in chat when prompted, or click "Enter Token Securely" button. The bot will save the new one automatically.

**Q: The bot isn't responding to my @mention in a channel.**
A: Make sure you're using `@QA-Agent` (exact name). In a DM, no @mention is needed — just type `generate test cases`.

**Q: Can I use a file that was shared with me (I'm not a team member)?**
A: Yes. Open the shared file in Figma, copy the URL from your browser, paste it. You just need view access to the file.

**Q: I shared a team page URL instead of a file URL and got an error.**
A: You need to open a specific design file, not your team/workspace homepage. Click into the file first, then copy the URL.

**Q: How long does generation take?**
A: Usually 1–3 minutes per page. Large pages with many screens may take up to 5 minutes.

**Q: Can teammates use the same bot?**
A: Yes. The bot is available to everyone in the workspace. Each person's Figma token is stored separately against their Slack account.

**Q: What if the Excel file already exists from a previous run?**
A: The bot overwrites it and uploads the new version. Previous versions are not kept.

---

## Tips

- **Always paste the design file URL** — not your profile, recents, or workspace page
- **Pick "Ready for DEV" pages** — those have the most complete designs and produce the best test cases
- **The bot works in DMs and channels** — DMs are cleaner for one-on-one use
- **Generation runs in the background** — you can close the chat and come back when it pings you

---

*For issues or questions, contact the team admin who set up the bot.*
