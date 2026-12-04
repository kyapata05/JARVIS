# JARVIS for Windows

## Stage 5 desktop mode

JARVIS starts in the Windows notification area when you sign in. Look under the hidden-icons arrow for the **J**. Green means it is listening for the wake word, grey means the microphone is paused, and amber means it is starting, restarting or announcing a reminder.

Right-click the icon for **Pause listening**, **Resume listening**, **Open Chat Console**, **Quick command**, **Open dashboard**, **Settings**, **View logs** and **Quit JARVIS**. Double-click the icon or press **Ctrl+Alt+J** to open Chat Console. Pause closes the voice worker and its Windows speech bridge. Reminders, focus timers and typed commands continue while paused. The pause preference survives a crash or a new sign-in. Quit stops the current session; the next sign-in starts it again.

### Type and listen in Chat Console

Select your earphones in Windows Sound before opening the console. Click **Mic on** in the header if you want to stop JARVIS from listening while you type. Keep **Voice on** for spoken replies through the browser’s selected output. **Stop audio** ends the current reply and **Read aloud** plays it again. The console uses the existing local Piper voice and runs synthesis in a short-lived process.

Try **“Search live cricket scores”** for source cards, **“Find files for README”** for files you can open from the result, or **“Open Chrome”** to launch an app. A confirmed screenshot appears inline. Actions that require permission show **Yes** and **No** in the conversation. The displayed transcript stays in the current tab and clears with **New chat**.

The status window appears at the bottom-right during a voice conversation. **Listening…** means JARVIS is taking your request. The window also shows when JARVIS is working or speaking, and disappears when you say **“abort”** or pause the microphone. Say **“Jarvis”** to start another conversation. Use **Show status window** in the tray menu to turn the indicator on or off.

Say **“Jarvis”**, wait for the beep, then ask **“What is two plus two?”** When the bar returns to **Listening**, ask your next question directly. JARVIS stays in conversation mode through pauses. Say **“abort”** or **“stop listening”** to return to wake-word standby. The first beep after starting or resuming can take a few seconds while Whisper loads. If you never hear a beep, pause the tray listener and run `python main.py --voice-check` from PowerShell to see what the microphone hears.

**“Open YouTube”** opens the site. **“Play Yellow by Coldplay on YouTube”** opens the matching search page. To open a particular video directly, include its YouTube link in your typed request.

Try **“Could you open Chrome?”**, **“Search live cricket scores”**, or **“Open this”** after a search. JARVIS asks which item you mean if a reference is unclear, and asks before opening a web result. The voice uses the local Piper Alan model and speaks the completed reply in one pass. Text mode still streams as the model generates it.

The dashboard is available from the tray and binds only to the local computer. It supports browsing, editing and deleting organizer records, action history, provider usage, diagnostics and backups. **Back up data** creates a consistent SQLite snapshot and a JSON export in data/backups. To restore a snapshot, quit JARVIS, preserve the current data/jarvis.db first, then copy the desired backup into its place and restart. Diagnostics shows the Gemini model, key status and daily request count. Logs rotate under data/logs.

To start the tray now after choosing Quit, double-click desktop_launcher.pyw in the project folder. To enable or repair the current user's sign-in shortcut, run this from PowerShell in the project folder:

    powershell -NoProfile -ExecutionPolicy RemoteSigned -File .\install_startup.ps1

To disable automatic startup, open **Win+R**, enter **shell:startup**, and remove the **JARVIS Desktop** shortcut. The project, logs and backups stay on D:. If another app owns Ctrl+Alt+J, the tray menu indicates the conflict and **Open Chat Console** remains available.

## Run JARVIS

Open PowerShell in this project folder. The voice loop uses Python 3.13.5, Windows PowerShell 5.1, and the installed English (United States) desktop speech recognizer. Command transcription uses the private local English Whisper installation on D:. Typed mode uses the Python standard library.

    python main.py

When the terminal says “Listening for Jarvis”, start with “Jarvis”. After the beep, ask “What is two plus two?” Expect to see the transcript and hear “Four.” Then ask “What makes the sky blue?” directly to try a follow-up. Say “abort” to end the conversation, “quiet” to interrupt speech, or “go to sleep” to pause the microphone. Press Ctrl+C to quit.

### Run the checks

In the same PowerShell window:

    python main.py --audio-test
    python main.py --device-check
    python -m unittest discover -s tests
    python main.py --text

The audio test exercises Windows wake recognition, local Whisper command recognition and silent input. The device check briefly opens the Windows default audio endpoints. For a room test, speak the example above and check the reply by ear. Typed mode accepts the same questions, uses no audio devices and exits with “quit”.

### Stage 2 memory, tasks and reminders

Say “Jarvis” before a voice command, or enter the command directly in text mode. Organizer commands run locally without a model or API key. JARVIS stores them in data/jarvis.db and reopens that file on every launch. Use the numbers returned by list commands to identify individual items.

| To do this | Example |
| --- | --- |
| Save and recall a fact | “Remember that my passport is in the blue drawer.” Then ask “Where is my passport?” |
| Organize or edit memories | Type “remember that [places] my charger is upstairs #travel”, “search memories for travel”, or “update memory 1 to my charger is downstairs”. |
| Remove memories | “Forget charger.” Review the matching numbers and say “yes” or “no”. |
| Track work | “Add task: finish report by Friday, high priority, project Studio.” Then ask “What's on my list today?” |
| Update work | “Update task 1 to submit report by Monday, high priority”, “mark the report as done”, “weekly review” or “delete task 1”. |
| Get a task nudge | “Good morning” or “task check-in” mentions one overdue task or one due within 24 hours. Set task_nudges_per_day to change the daily limit or to zero to disable it. |
| Schedule a reminder | “Notify me in 30 seconds”, “set reminder for the 30 sec from now”, or “remind me to call the bank tomorrow at 10 AM”. A time-only reminder says “Time's up”. JARVIS reads back the scheduled time and asks before saving an ambiguous time. |
| Handle a reminder | “List reminders”, “snooze reminder 1 for 10 minutes”, “dismiss reminder 1” or “cancel reminder 1”. Dismiss finishes one occurrence. Cancel stops a pending recurring reminder. |

**When a reminder falls due**, the running tray app requests a Windows notification and reads it aloud, even with the microphone paused. An open Chat Console shows the alert in the conversation. Terminal text mode prints alerts while waiting for input. A running session repeats an unacknowledged reminder once after five minutes, marks it missed and reports it at the next interaction. A reminder that falls due while JARVIS is closed is announced as missed on the next launch. The missed entry stays visible until dismissed or snoozed. The next future occurrence of a recurring reminder keeps its original local clock time.

**Try the restart check** in PowerShell. Start with a separate database so the practice reminder stays out of your everyday list.

    python main.py --text --database data/practice.db

Enter “remind me to stretch in 20 seconds”, then “quit”. After 20 seconds, run the same command again. Expect “You missed a reminder: stretch” at startup. Enter “list reminders” to see the missed entry. On another restart it stays in the list without repeating the startup announcement. Repeat with voice mode by leaving out --text to hear it aloud.

Run the app while you want live alerts. While the computer is off or JARVIS is closed, delivery waits until the next start. Windows notification settings control balloon visibility. The local SQLite file contains readable personal data. Use a short keyword or a listed number if a spoken search matches several items.

### Stage 3 web search and Windows controls

Start from PowerShell on D: with `python main.py` for voice or `python main.py --text` for typing. Local actions return directly. If work takes over 300 milliseconds JARVIS acknowledges the request while it continues. Model text appears incrementally and speech starts at a sentence or clause break. You can say “quiet” to interrupt speech. The first model request after idle can take several seconds.

| Try saying | What happens |
| --- | --- |
| “What's the latest news?” or “latest news about space” | Reads recent attributed headlines. News uses BBC or Google News feeds and checks publication times against a 48-hour window. |
| “Search the web for solar energy” | Reads titles and snippets from Bing search results. “Open the source” offers to open the first link. “Save search to notes” writes source links under data/notes on D:. |
| “Open Chrome”, “open VS Code” or “open Spotify” | Launches the installed app by name. Edit apps in config.yaml to change the allowlist. Other registered apps require confirmation. |
| “Open website example.com”, “find files for report”, “open file README.md” | Website launches ask first. File searches use allowed_folders. Relative paths start in the JARVIS project. Supported documents outside an allowed folder require confirmation. |
| “Delete file D:\\path\\example.txt” | JARVIS reads back the full path. “No” leaves the file intact. “Yes” permanently deletes that single file after an identity check. Confirmations expire after 90 seconds and another command cancels them. |
| “System status”, “set volume to 30”, “mute”, “unmute”, “play music”, “pause music”, “next track” | Reports local system state or sends a Windows media command. Playback controls depend on the active player. |
| “Read clipboard”, “write clipboard hello”, “take a screenshot”, “lock screen” | Replacing clipboard text, saving a screenshot or locking Windows asks for confirmation. Screenshots go under data/screenshots on D:. |

Search sends the query to the selected search provider. Results are read as data and cannot execute commands. Full articles open only on request. The desktop integration accepts named operations and never passes your words to a shell. Run `python -m unittest discover -s tests` to repeat the confirmation, search, conversation and restart checks.

### Stage 4 voice and daily tools

Run these in PowerShell from D:\\J.A.R.V.I.S. The default Windows microphone stays selected. A new process picks up the local Whisper model. For the clearest turn boundary, say “Jarvis”, wait for the short beep, then speak your request. If the wake phrase is unreliable, use push-to-talk. Press Enter in the terminal for each request, then speak after the beep.

    python main.py --voice-check
    python main.py --push-to-talk
    python main.py

Voice check prints the microphone, one transcription and the peak signal level. It never runs the transcribed request. If the input is very quiet, check the input level for the default recording device in Windows Sound settings. Voice recordings stay in memory and low-confidence transcriptions are discarded. To install the local recognition and voice models on a fresh checkout, run `python setup_speech.py`.

| Feature | Example |
| --- | --- |
| Study cards | “Help me memorize this: the capital of Australia is Canberra.” For a custom card, say “add study card what is the capital of France answer Paris”. Type a topic in brackets or separate multiple facts with semicolons. |
| Quizzes | “Quiz me”, “quiz me on geography”, “quiz progress”, “resume quiz”, “stop quiz”, “schedule daily quiz at 8 AM”. Each session selects up to five due cards. Unfinished questions, scores and review dates survive restarts. If a paraphrase is unclear, use “mark correct” or “mark wrong”. |
| Briefing | “Good morning” reads the date, time, today's tasks, overdue count, next reminder and any due quiz cards. Optional weather uses Open-Meteo when city is set in config.yaml. |
| Notes | “Note this down: buy a spare charger”, “search notes for charger”, “read my notes from yesterday”. Notes carry local timestamps. |
| Routines | “List routines”, “study mode”, or “create a routine called deep work that opens Chrome then starts focus timer for 25 minutes”. Run it with “run deep work”. Supported steps include allowlisted apps, volume, media playback and focus timers. A “play playlist” step followed by an HTTPS playlist URL asks before opening it. |
| Focus | “Start a focus timer for ten minutes”, “focus status”, “stop focus timer”. A bare “start focus timer” uses 25 minutes. JARVIS announces the end once through the terminal or Windows speech. A timer that expires while closed is announced on the next launch. |

### Settings and troubleshooting

Edit config.yaml using its existing JSON syntax (a subset of YAML). Set speech_backend to “piper” for Joe or “windows” for a Windows desktop voice. In Windows mode, empty voice selects the default. The Windows Sound settings select the default input and output. City is blank until Mohit adds one. The apps list contains Chrome, VS Code and Spotify.

The wake_confidence value ranges from 0 to 1. Raise it if unrelated speech wakes JARVIS, or lower it if the wake word gets missed. The abort_confidence value controls how easily you can interrupt an answer. In an active conversation JARVIS waits for speech through pauses and starts processing after roughly half a second of silence. The listen_seconds setting controls the microphone check and push-to-talk mode. The session_idle_seconds setting controls when short-term conversation history expires. Edit system_prompt.txt to change the assistant's tone.

If the speech engine cannot start, check Windows microphone privacy permissions, the default recording device and the English (United States) speech language. Use headphones if your speakers trigger recognition. Typed mode also works independently. The local arithmetic path works without a provider. General replies depend on a running model and can take longer on the first request.

The default provider is `gemini`, which runs general conversation on Google's servers. It keeps Ollama out of the reply path, including when the key is missing or the connection or quota fails. Arithmetic, organizer actions and named Windows controls still work locally. For existing installations that explicitly need Ollama, `local` remains available, and `auto` keeps the legacy Groq-first option with an Ollama fallback.

For provider diagnostics, open data/logs/jarvis.log. It records timestamps, provider outcomes and error types. Conversation text and keys stay out of the rotating log.

## Voice and action flow

| Layer | First implementation | Free fallback |
| --- | --- | --- |
| Activation | Windows System.Speech listens for “Jarvis” and “Hey Jarvis” with a local phrase grammar. | Typed input. |
| Transcription | Windows desktop dictation with a small arithmetic grammar for easily confused number words. | Typed input. |
| Reasoning | Gemini 3.1 Flash-Lite for general replies, with no local language model loaded. | Local commands keep working without a provider. |
| Speech | Piper generates a complete local reply in Alan's voice. | Windows System.Speech or text mode. |
| Actions | A Python router validates named tools and their arguments. Require confirmation for destructive, external or system-changing actions and enforce five calls per request. | Give a typed or spoken explanation when an action is unavailable. |
| Memory and reminders | SQLite holds the schedule. A Python worker checks due times once a second and reconciles overdue records at launch. | Text-mode alerts and a persistent list of missed reminders. |
| Search and weather | Use DuckDuckGo results with source links and Open-Meteo for local forecasts. | Query Wikipedia for background facts. Timestamp cached forecasts when offline. |
| Interface | Start with a terminal for typed input. Add pystray controls, Windows notifications and a localhost dashboard in Stage 5. | Terminal controls and a text list of missed reminders. |
| Settings | Keep preferences in config.yaml and credentials in an ignored .env file. | Use local-only defaults when credentials are missing. |

The wake detector and speech synthesis run locally. Each command has a bounded recording duration. A silent recording returns to listening during a conversation. “Abort” ends the conversation. The tray label shows whether JARVIS is waiting for the wake word or in a conversation.

## Set up Gemini

1. Create a key in a Free Tier project with billing disabled. [Google AI Studio API keys](https://aistudio.google.com/app/apikey)
2. Right-click the JARVIS tray icon, choose **Set Gemini API key**, and paste the key into the masked prompt in the local terminal. You can also run `python setup_gemini.py` from the project folder.
3. Setup sends a short connection test and saves a working key in the ignored `.env.gemini` file. JARVIS picks it up on the next request. Keep this file and your key private.

Gemini 3.1 Flash-Lite offers free text generation on eligible projects. JARVIS defaults to a 40-request daily ceiling of its own and Google also enforces the project's quota. Review the project's rate limits in AI Studio. [Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing) · [Rate limits](https://ai.google.dev/gemini-api/docs/rate-limits)

JARVIS sends conversation text and recent conversation history to Gemini. Google may use free-tier content to improve its products. The microphone stream and Piper speech generation stay on the PC, and Windows actions still go through the local command router. Say “abort” when you finish a voice conversation to return to standby and release the local speech models. [Gemini API terms](https://ai.google.dev/gemini-api/terms)

## Planned project layout

    main.py              Voice and typed entry points
    config.yaml          Voice, devices, city, providers and allowlists
    system_prompt.txt    Mohit's editable assistant personality
    core/                Audio, sessions, model adapters and permission checks
    tools/               One module per feature group
    data/                Database, backups and rotating logs
    ui/                  Tray and local dashboard
    tests/               Voice-loop fixtures and tool behavior checks

## Checkpoints

1. Voice loop — ask “What's two plus two?” through text and voice. Expect “Four” and a return to idle.
2. Memory, tasks and reminders — save a reminder, restart and verify it fires or appears as missed.
3. Search and computer control — verify a source, open an allowed app and decline an action requiring confirmation.
4. Study and routines — grade a quiz answer, check its next review date and run a focus timer.
5. Background operation — verify startup, pause/resume, crash recovery, dashboard access and backup restoration.
6. Review measured performance and limitations before choosing enhancements.

## Check Stage 0

In PowerShell from the project folder, run the following. Expect two True results for the plan and the key template. No microphone access or account is needed for this check.

    Test-Path .\README.md
    Test-Path .\.env.example

## Stage 6 review

### Voice input

The Windows recognizer accepted “Jarvis” and “abort” from synthetic speech. Whisper transcribed “What is two plus two?” as “What is 2 plus 2”, which the local command handler answered correctly. Silence produced no command. Recognition of Mohit's own voice through the headset is still pending. Windows previously reported a 4% headset signal during the user's microphone test.

For the live check, say **“Jarvis”**, wait for **Listening…**, then ask **“What is two plus two?”** The expected reply is **“Four.”** Ask another question without repeating the wake word to verify that the conversation stays open.

### Ending a conversation

The automated voice test accepted another command after silence, then ended the conversation on “abort”. The Windows tray test verified that the bar stays hidden in standby, appears during a conversation, and hides on abort and pause. The same sequence still needs a headset test. Say **“abort”** while the bar says **Listening…**. The bar should disappear. Say another ordinary phrase and expect no response, then say **“Jarvis”** again to start a new conversation. **Pause listening** in the tray closes the microphone entirely.

### Gemini and memory

A live text request to Gemini 3.1 Flash-Lite returned in 2.06 seconds. Ollama stayed off. The installed JARVIS process group used approximately 350–355 MiB of combined resident memory in standby, including the Windows speech bridge and tray. An isolated active speech test reached 535 MiB resident and about 2.81 GiB of private committed memory in the voice worker. That private commitment is separate from how much of the worker is physically resident. Most of it appeared when Whisper initialized. Reducing Whisper from four threads to two only slightly lowered the observed memory. Gemini mode recycles the local voice worker after “abort” to release the speech models.

### Ranked improvements

| Rank | Improvement | Value | Effort | Reason |
| --- | --- | --- | --- | --- |
| 1 | Headset calibration and input selection | High | Medium | Show the selected input, signal level and wake matches in one test. |
| 2 | Lower-memory speech recognition profile | High | Medium | Compare a smaller local model on Mohit's voice before changing the default. |
| 3 | Tray push-to-talk | High | Small | Start a voice request from a hotkey when the headset misses the wake word. |
| 4 | Live sports score cards | High | Medium | Show the score, match state, source and update time in one place. |
| 5 | Quick microphone mute hotkey | High | Small | Close the recording devices without opening the tray menu. |
| 6 | Reminder delivery history | Medium | Small | Show when a reminder fired, was snoozed or was recovered after restart. |
| 7 | Windows Calendar integration | Medium | Medium | Include the next appointment in the morning briefing. |
| 8 | Document summaries from an explicit file | Medium | Medium | Summarize a chosen PDF or document without exposing the rest of the workspace. |
| 9 | User-approved screen context | Medium | Large | Give “open this” or “search this” a visible target when requested. |
| 10 | Restore preview for backups | Medium | Medium | Show the backup date and record counts before replacing organizer data. |
