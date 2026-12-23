# Voice and screen control in Oracle Java desktop

Both tools run in Oracle's desktop window on your PC. Opening a tool leaves the microphone off and the screen uncaptured.

## Listen and dictate

1. Open **Voice** with **Ctrl+4**. Review or paste the text in **Listen**. Choose a reading speed. Select a passage to hear only that part, or leave everything unselected to hear all of it.
2. Click **Read aloud**. Click **Stop** or press **Esc** to interrupt it. The reader skips common Markdown marks, web addresses and fenced code. Use up to 32,000 characters.
3. For voice typing, click **Start dictation**. Wait for **Listening**. Speak in short phrases with a pause between them. The words appear after each phrase.
4. Click **Stop** after the last phrase appears. Edit the transcript, then choose **Add to draft**. You still decide when to send the message.

Switching away from the Voice window or closing it stops dictation. A session lasts about 90 seconds. Starting another session appends more text. If a phrase is missing, repeat it or type the correction. Avoid speaking private account details.

Windows PowerShell runs a fixed local bridge to the installed Windows desktop speech synthesizer and dictation recognizer. Text travels through private process pipes. Oracle does not write audio files, change system volume, download speech packs or use a cloud speech service. Windows determines the default audio devices, desktop voice and recognition language. If a voice or microphone is unavailable, check the Windows speech language, microphone permission for desktop apps and default devices.

This edition uses Windows desktop speech. It does not include the earlier Whisper, Kokoro or Piper downloads, hands-free conversations or automatic reading of streaming replies.

## Work with one area of the screen

1. Put the intended app on your main display. Close sensitive windows first. Open **Screen control** with **Ctrl+5** and click **Select area**. Oracle temporarily hides its window. Drag around only the relevant part of the display. Release to capture it or press **Esc** to cancel. The selector times out after 45 seconds.
2. Review the picture. **Discard** clears it. For manual control, click the desired point in the preview and choose **Move pointer**, **Click once**, **Scroll up** or **Scroll down**.
3. Optionally, type a short question such as “Where is the zoom slider?” Click **Share with Oracle** and confirm. This sends the reviewed image and question to your installed local vision model for one suggestion. A vision model can misread the screen. Check the marker, change the target yourself or discard the suggestion.
4. Click **Review action**. Examine the magnified target and the action name. Cancel if anything looks wrong. **Approve once** authorizes only that action. Keep the pointer still and release any modifier keys.
5. Oracle hides its window and compares the area with a fresh capture. It stops if the target changed, the scene changed substantially, the pointer moved or the selection is over three minutes old. A new action needs a new selection and approval.

The preview uses only the selected rectangle on the primary display, from 48 × 48 pixels to 12 megapixels. Automatic suggestions use a smaller in-memory JPEG if the long side exceeds 1,440 pixels. No screenshot history is saved by this tool. The model request uses Oracle's local loopback endpoint, bypasses proxies and refuses redirects or an external backend override. Local model software may retain context in memory. Discarding a picture cannot retract a request already delivered to the model.

Screen control has no remote input endpoint, keyboard injection, app launcher, continuous capture or unattended action loop. The visual check cannot establish which application owns a pixel or guarantee that a window will stay still. Scrolling follows Windows focus settings. For account sign-ins, trades, payments, destructive operations and security prompts, operate the application yourself. Never select an area containing private information. If the marker is inaccurate on a scaled display, cancel and use the app directly.

## Verification

The headless VoiceTest and ScreenTest cover text cleanup, local transport encoding, review before insertion, image scaling, point mapping, accepted suggestions, rejected actions, changed scenes, pointer movement and single-use approval. They use synthetic pixels and a simulated pointer. They never start a microphone, play speech, call a live model, capture the desktop or send system input. Device availability and display scaling still need a hands-on check on the intended PC.

The optional VoiceLiveCheck ran on Windows with Java 8 Update 321, 64-bit. The normal desktop session exposed two voices and one US English recognizer. A restricted sandbox reported zero recognizers. The check synthesized “blue mountain” into a 69,472-byte in-memory wave and recognized it correctly with 99% confidence from three choices. Free dictation matched the words after normalizing case and trailing punctuation, with just 13% confidence. Oracle now keeps low-confidence phrases for manual review. This test used neither speakers nor a microphone and does not measure accuracy on live speech.

ScreenLiveCheck is an optional, separate local vision check. Supply an already-running Oracle loopback URL as its only argument. It submits a generated picture of colored shapes, asks for a pointer suggestion and checks the location. It cannot take a screenshot or operate the pointer. This check is outside the standard test suite.
