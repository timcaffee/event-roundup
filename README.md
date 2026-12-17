# Event Roundup

A desktop app for Windows and Mac that builds your weekly events email. It reads
**Planning Center Calendar**, **Google Calendar** and **Planning Center Registrations**, checks
that all three agree, proofreads the copy, and creates a **draft** campaign in **Mailchimp**
with a Register button for every event that has a signup. It never sends anything. A person
reviews the draft in Mailchimp and clicks send.

When you open the app, it shows up in your web browser. It runs only on your computer, and
your keys stay on that computer.

---

## Part 1: Publishing the download page (one time, about 20 minutes)

GitHub builds the Windows and Mac apps for you and gives you a page where staff can download them.
A free account is enough.

1. **Create a GitHub account** at github.com if you don't have one.
2. **Create a repository.** Click **+** (top right) → **New repository**. Name it `event-roundup`.
   Choose **Private** (staff will need GitHub access to download) or **Public** (anyone with the
   link can download the app; your keys are never in it). Click **Create repository**.
3. **Upload the files.** On the new repo page, click **uploading an existing file**. Unzip
   `event-roundup.zip` on your computer, open the `event-roundup` folder, select **everything
   inside it**, and drag it onto the page. Click **Commit changes**.
4. **Add the build recipe.** Uploading by dragging usually skips the hidden `.github` folder, so add it by hand:
   **Add file** → **Create new file**. For the name, type exactly `.github/workflows/build.yml`.
   Open `SETUP-build.yml` from the unzipped folder in a text editor, copy all of it, paste it in, and click **Commit changes**.
5. **Wait about 10 minutes.** The Windows and Intel Mac downloads are published first. The Apple Silicon
   download is added to the same release when GitHub has a free Apple Silicon machine, which sometimes takes longer. Open the **Actions** tab to watch it. When the run has a green check,
   go to the repo's main page → **Releases** (right side). Your downloads are there.

Every time you change a file on GitHub, it builds a new version automatically.

**Link to share with staff** (always the newest version):
`https://github.com/YOUR-NAME/event-roundup/releases/latest`

## Part 2: Installing on each computer

| Computer | Download | Install |
|---|---|---|
| Windows | `EventRoundup-Windows.exe` | Double-click it. Optional: move it into Documents and pin it to Start. |
| Mac with Apple Silicon (M1 or newer) | `EventRoundup-Mac-AppleSilicon.zip` | Double-click the zip, then drag **Event Roundup** into **Applications**. |
| Intel Mac | `EventRoundup-Mac-Intel.zip` | Same as above. This one also runs on Apple Silicon Macs (macOS may offer to install Rosetta the first time), so use it if the Apple Silicon file isn't there yet. |

Not sure which Mac you have? Apple menu → **About This Mac**. If it says "Chip: Apple M…", you have Apple Silicon.

**First launch: one-time security warning.** The app isn't signed with a paid developer
certificate, so your computer asks once:

- **Windows:** "Windows protected your PC" → click **More info** → **Run anyway**.
  If antivirus quarantines it, mark it as allowed (unsigned apps built with this tool are sometimes flagged).
- **Mac:** open the app. When macOS says it can't be verified, click **Done**. Then go to
  **System Settings → Privacy & Security**, scroll down, and click **Open Anyway** next to Event Roundup.
  If macOS instead says the app is "damaged", open Terminal and run:
  `xattr -dr com.apple.quarantine "/Applications/Event Roundup.app"`

After that, it opens normally.

## Part 3: Using the app

1. Open **Event Roundup**. It opens a tab in your browser.
2. Click **Try it with sample data** to see how it works without any accounts.
3. Go to **Settings** and fill in:
   - **Planning Center:** api.planningcenteronline.com/oauth/applications → *Personal Access Tokens* → New.
     Copy the Application ID and Secret. The account needs access to Calendar and Registrations.
   - **Google Calendar:** Google Calendar → Settings → your calendar → *Integrate calendar* →
     **Secret address in iCal format**.
   - **Mailchimp API key:** Mailchimp → Profile → Extras → API keys.
   - **Mailchimp audience ID**, from name and reply-to email.
   - Your church name, time zone and the wording for the email. The subject, preview text, opening and
     closing can include `{dates}` (e.g. January 5–20), `{first}` (first event) and `{and_more}` (" + 3 more").

   Click **Test connections**, then **Save settings**.
4. On **Build email**, choose the dates: tap **Next week**, **Next 2 weeks**, **Rest of this month**
   or **Next month**, or type any **From** and **To** dates (one day up to a year). Click **Find events**.
5. The app lists **every event it found in all three apps** for those dates. It ticks the ones it
   suggests and shows why, in green (reasons for) and red (reasons against). Tick or untick
   anything, or use **Suggested / All / None**.
6. Choose **Check only** or **Check, then create Mailchimp draft**, and click **Build email**.
7. Read the results. Fix any **errors** in Planning Center or Google, then run it again. When it's
   clean, open Mailchimp → Campaigns, review the draft and send it.

For a standard week the email heading says "Coming up: week of January 3". For other ranges it shows
the dates, like "Coming up: January 5–20".

### How suggestions work

Each event gets points. Events with enough points are pre-ticked:

| Counts for | Counts against |
|---|---|
| Registration is open (+3) | Looks internal: staff, elders, rehearsal, setup… (−5) |
| Featured in PCO Calendar (+2) | Happens regularly without registration, like weekly worship (−4) |
| Has a description (+1) | Registration is full (−2) |
| Multi-day event (+1) | Only on Google Calendar (−2) |
| You included it last time (+5) | No description (−1), you left it out last time (−6) |

Nothing in PCO Calendar is dropped without telling you. Events that are **hidden from Church Center**,
**pending approval** or **canceled** still appear in the list, unticked, with the reason in red. Tick
one to include it anyway. Hidden and pending events you've included before are ticked again
automatically, but canceled ones never are. The list also includes open signups in Registrations that
aren't on PCO Calendar, and events that are only on Google Calendar, so nothing gets missed. If you include one of those, the report flags it for a second look.

The app remembers what you include or leave out, by event name, and suggests the same next time. Change the
"internal" words or clear the remembered choices in **Settings → Checks**. The proof report lists the
events you left out and why.

Use the **Quit** button when you're done. The app also stops on its own 15 minutes after you close its tab.

Each computer keeps its own settings, so every staff member enters the keys once.
Reports are saved in **Documents → Event Roundup**, and **Past runs** lists them.

## Look and feel

The email and the app follow the **Evanston Vineyard 2026 style guide**: Royal Blue (#2d35a2) as the
main color, Light Cool Gray backgrounds, Bold Red for "full" events and errors, Big Caslon for headlines,
and Neue Haas Unica (or Helvetica Neue/Arial) for everything else. The header uses the Evanston Vineyard
wordmark, the crown-of-thorns icon and the brand's grid. The footer matches the color letterhead.

The first time you create a Mailchimp draft, the app uploads the logo artwork to your Mailchimp
account's image storage (File Manager) so the email can show it. After that it reuses the same images.
Turn the artwork off, or change the main color, in **Settings → Email copy**.

Fonts in email: Big Caslon shows on Apple devices, which ship with it. Elsewhere the headline font falls back to
Libre Caslon Display (a free look-alike) where the email app allows web fonts, and to Georgia where it doesn't.
Neue Haas Unica isn't available in email apps, so body text uses Helvetica Neue or Arial, the substitutes the guide names.

## What it checks

**Across the apps** (PCO Calendar is treated as the source of truth)
- Start time or date differs between PCO Calendar and Google Calendar or Registrations → **error**
- End time, location or name differs → warning (room numbers must match exactly)
- An event links to registration but no matching signup exists, or the link goes to a different signup → warning
- Signup is full → warning. The email says "This event is full" and the button reads "Join the waitlist"
- Registration link doesn't open → **error**
- On Google Calendar but not PCO Calendar, or an open signup with no calendar event → warning (left out of the email)

**Proofreading**
- A day or date written in a description that disagrees with the real event → **error**. A time that disagrees → warning.
- Possible misspellings (lowercase words only, so names aren't flagged; add words in Settings)
- Repeated words, double spaces, ALL CAPS, missing descriptions
- Leftover template text or empty links in the finished email → **error**
- Mailchimp's own send checklist

If there are any errors, no draft is created unless you tick **Create the draft even if there are errors**.

## Where things are stored

- Settings and keys: Windows `%APPDATA%\Event Roundup\settings.json`, Mac `~/Library/Application Support/Event Roundup/settings.json`.
  The file is readable only by your user account. Anyone who can sign in to that account can read it, so treat the computer accordingly.
- Reports: `Documents/Event Roundup/`.

## For developers

```
pip install -r requirements.txt
python EventRoundup.py                 # run the desktop app from source
python -m roundup --sample --dry-run   # command-line version (uses .env + config.yaml)
python -m roundup --start 2027-01-05 --end 2027-01-20   # any date range
python -m roundup --days 14            # two weeks from the usual start day
python -m roundup --suggest            # list every event with its suggestion and reasons
python -m roundup --suggested          # build the email from the suggested events only
python -m pytest                       # tests
pyinstaller EventRoundup.spec          # build the app for the computer you're on
```
Change the email design in `roundup/templates/newsletter.html.j2` and the app screens in `roundup/data/ui/index.html`.
