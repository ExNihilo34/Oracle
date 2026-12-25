# Google in Oracle

New in Oracle 3.6. There are three separate things, and only the first one works without setup:

| What | What you need | Cost |
|---|---|---|
| **Public transport**: "best way to the airport by train" | Nothing | Free |
| **Gmail, Google Calendar and Google Drive** | A Google sign-in, set up once (about ten minutes) | Free |
| **Google Maps**: ratings, opening hours, live traffic | A Google Maps key and a payment card at Google | Free up to a monthly amount; Oracle stops below it |

Everything below is done in **Settings → Tools → Google**, on the computer that keeps your chats. If your other
machines show that computer's chats (Settings → Machines), set it up only there.

## Gmail, Calendar and Drive

Google lets a program into an account only when it is registered. Oracle's code is public, so a registration inside it
could be misused by anybody. That is why you make one of your own, for your account only.

### 1. Make a project

1. Open [Google's console](https://console.cloud.google.com/projectcreate) and sign in with the Google account Oracle
   should use.
2. Name the project, for example `Oracle`, and press **Create**. You don't need to enter a card for this.

### 2. Switch on the three services

Open each page, check that your project is chosen at the top, and press **Enable**:

* [Gmail API](https://console.cloud.google.com/apis/library/gmail.googleapis.com)
* [Google Calendar API](https://console.cloud.google.com/apis/library/calendar-json.googleapis.com)
* [Google Drive API](https://console.cloud.google.com/apis/library/drive.googleapis.com)

### 3. Say who may use it

1. Open [Google Auth Platform](https://console.cloud.google.com/auth/overview) and press **Get started**.
2. Give it a name (`Oracle`) and your email address.
3. At **Audience**, choose **Personal** if it is offered: only your own account can then sign in, and the sign-in lasts.
   If it isn't offered, choose **External** and add your own address as a test user. Google then ends the sign-in every
   7 days, and you sign in again in Oracle.
4. Finish the form.

### 4. Make the key file

1. Open [Clients](https://console.cloud.google.com/auth/clients) and press **Create client**.
2. As the type choose **Desktop app**, and press **Create**.
3. Press **Download JSON**. This file is the key. Don't send it to anybody. Once Oracle has it, you can delete it.

### 5. Sign in

1. In Oracle, open **Settings → Tools → Google**, press **Choose the file** and pick the file you downloaded.
2. Press **Sign in with Google**. Google's page opens in the browser of that computer.
3. Google may say that it hasn't verified the app. The app is the one you just made: press **Continue**.
4. Tick **every box**, then **Continue**. The page says "Oracle is signed in to Google".

Each service has a switch there, if chats should use only some of them.

### What you can ask

* "Do I have unread mail from the bank?" "What does the attached PDF say?" "Reply that Friday works."
* "What's on my calendar tomorrow?" "Put the dentist on Thursday at 3:30 PM." "Decline the meeting on Monday."
* "Find my budget spreadsheet and tell me what I spent on food." "Save this plan as a Google Doc."

**Oracle asks before it acts.** Before it sends, saves, changes or deletes anything, it shows you all of it with
**Allow** and **Don't allow**. There is no "allow all". This also protects you from an email that tries to give the model
orders: the most it can cause is a question you answer with no. That is the mode **Ask** under **+ → Permissions**. In
**Auto** Oracle still asks before it sends anything or invites somebody, and before it deletes for good, but writes
drafts, labels and your own calendar entries by itself. In **Bypass** it asks about none of this, so an email that
misleads the model can then make it send something.

### What it can't do

* Change a Google Doc, Sheet or Slides file you made yourself. It can read them, save new ones, and replace the content of
  files Oracle made. (The Claude app can edit them beside the chat.)
* Share, move or delete files in Drive, delete mail for good, or attach files to a new email. (A forwarded email keeps its
  attachments.)
* Work in project chats and threads, or with a context size under 16K.
* Ask on Android: the Android app doesn't have the buttons yet. Answer in a browser or on the iPhone.
* On an iPhone app older than 3.6, a long email can be cut off in the question. Read it on the computer before you allow it.

### Where things are kept

The sign-in is in `google.json` in Oracle's data folder. On Windows it is encrypted for your Windows user; on a Mac only
your user can read the file. Oracle never sees your password. What a chat reads goes to the model on your own machines.

**Sign out** in Settings makes Oracle forget the account and tells Google that the permission has ended. You can also end
it on [Google's page of connected apps](https://myaccount.google.com/connections).

## Google Maps key

Directions, public transport and places work without this. With a key, places get ratings and today's opening hours,
driving times count the traffic of the moment, and public transport comes from Google.

**Google asks for a payment card before it gives a key.** It charges only for use above a free amount each month. Oracle
counts its requests and stops at 900 place searches and 4,500 routes a month; Google's free amounts were 1,000 and 5,000
in December 2026 ([Google's price list](https://developers.google.com/maps/billing-and-pricing/pricing)). After that,
and whenever Google doesn't answer, Oracle uses the free services. If other programs use the same project, their requests
count too, and Oracle can't see those.

1. In the console, set up [billing](https://console.cloud.google.com/billing) for your project.
2. Switch on the [Places API (New)](https://console.cloud.google.com/apis/library/places.googleapis.com) and the
   [Routes API](https://console.cloud.google.com/apis/library/routes.googleapis.com).
3. Under [Credentials](https://console.cloud.google.com/apis/credentials), press **Create credentials → API key**. Restrict
   the key to these two APIs.
4. Paste it at **Google Maps key** in Oracle and press **Save**.

For extra safety, set a daily limit at Google too: open the API's **Quotas** page and lower the requests per day.

## When something doesn't work

* **"The Gmail API is not switched on"**: do step 2 for that service, wait a minute, and ask again.
* **"Not allowed on Google's page"**: a box wasn't ticked. Press **Sign in again** and tick them all.
* **"Google has ended Oracle's sign-in"**: sign in again. If this happens every week, the audience in step 3 is
  **External**.
* **The model says it can't read email**: it needs a model that can use tools and a context size of 16K or more.
