# YuriVB

A text-to-speech app for Windows. It has a game mode, an idle mode, and a pop-out window you can open over a full-screen game.

## Download and install

1. Go to the [**latest release**](../../releases/latest) and download **`YuriVB-Setup-<version>.exe`**.
2. Run it. You don't need Python or anything else.
3. **Windows warning:** the installer isn't code-signed (signing certificates cost money), so Windows may show *"Windows protected your PC"*. Click **More info → Run anyway**. Some antivirus programs can also wrongly flag apps built with PyInstaller.

Good to know:
- YuriVB **always runs as administrator**. That way its hotkeys work in every game, including games that run as admin. Windows asks *"Do you want to allow this app to make changes?"* each time you open it. Click **Yes**.
- The installer asks for admin rights once, and installs to *Program Files*.
- During setup you can choose a desktop shortcut and **Start YuriVB when I sign in**. The start-at-sign-in option uses a Windows scheduled task, so it starts with admin rights *without* the prompt.
- Only one copy of YuriVB runs at a time. Opening it again just brings the existing window to the front.
- YuriVB appears in the Start menu. Uninstall it from *Settings → Apps* like any other program.
- **AI voices:** enter your own API key in the Voice tab. Keys are stored only on your PC.

## Updating

From version 1.8.2, YuriVB updates itself.
- When a new version is out, an **⬆ UPDATE** button appears at the top of the window. Click it to read the patch notes (what was **added** and what was **fixed**), then click **Update now**.
- YuriVB downloads the new installer from this page, checks it with GitHub's SHA-256 checksum, then closes, installs and opens again by itself. Your settings, sounds and voices are kept.
- You can also check by hand under **Settings → Updates**, read every version's patch notes there, or skip a version you don't want.
- YuriVB checks on its own about once a day, but **only in idle mode**, so game mode never uses the internet. You can turn the automatic check off.
- On older versions (1.8.1 and before), download the newest installer and run it once. It installs over the old version.

## Look and feel

- A Windows 11 style window. The sections (**Speak, Soundboard, Voice, Audio, Settings**) and the minimise, maximise and close buttons all sit in one bar at the top. Drag the bar to move the window, double-click it to maximise, and drag the edges to resize.
- **Settings → Appearance** has the theme (*Match Windows*, *Dark* or *Light*) and the highlight colour. The highlight can match your Windows accent colour, or use any HEX code like `#ff4f9a`. You can also click the square to pick a colour, or choose a preset.
- **Themes:** besides *Match Windows*, *Dark* and *Light*, there are free **Christmas** and **Halloween** themes.
- **Secret themes:** there are 11 hidden themes to find. Each one has a hint under **Settings → Appearance → Secret themes**. The codes are words or phrases, and capitals, spaces and punctuation don't matter. You can also get a code from a friend.
- **Settings → Pop-out** has the **background opacity** for the in-game pop-out. Lower it to see more of the game behind the box. The text stays solid.
- **Settings → Game mode** can make the main window see-through while you're in game mode.
- The **GAME MODE / IDLE MODE** pill in the top bar switches modes with one click.

## Soundboard

- **Folders:** the left side of the Soundboard lists **All sounds**, **Unsorted** and your own folders. Click **+ New folder** to make one. Double-click a folder to rename it, and right-click it to rename or delete it. Right-click a folder and choose **Tile colour** to change its tile. To move a sound, right-click it and choose **Move to folder**.
- **Playing sounds:** double-click a sound, or select it and press **Enter**. The strip under the list has the selected sound's play button, key, volume, trim, rename (F2), move and remove buttons.
- Click **Add sounds…** to add WAV, MP3, OGG or FLAC files. They go into the folder you have open. YuriVB keeps its own copy, so a sound still works if you move or delete the original.
- Select a sound and click **Set key** under the list, then press any key or combination, for example `F9`, `Num 5`, `Ctrl+1` or `Alt+Shift+H`. **Esc** cancels and **Backspace** removes the key.
- Bound keys work everywhere, including in games. The game still receives the key press, so choose keys your game doesn't use.
- Sounds play through the same output as the voice, so friends hear them too if you use a virtual cable. They can also play on your **Also play on** device. Speech and sounds can play at the same time.
- **Sound keys work while you play:** you can hold other keys, like W to walk or Shift to run, and still press a sound's key.
- **Stop key:** choose **Options → Set a key that stops all sounds** (also in **Settings → Hotkeys**). It stops the soundboard but not speech.
- **One sound at a time:** turn this on under **Options** and playing a sound cuts off the current one.
- Each sound has its own volume, and there's a master volume. Your **Stop** hotkey stops speech and every sound.
- **Balanced volumes:** YuriVB measures how loud each sound is and plays them all at the same level, so quiet clips are turned up and loud ones turned down. The volume sliders still work on top of that. Turn it off under **Soundboard → Options → Balance sound volumes**.
- **Trim:** select a sound and click the scissors button under the list to cut off the start or end. Drag the two handles over the waveform (or type the times), press **Preview** to hear it, then **Save**. Nothing is deleted from the file, so you can widen it again or click **Use whole sound**. A trimmed sound's scissors button is highlighted.

## Voice input (speech to text)

Speak or whisper into your microphone, and YuriVB says it out loud with your chosen voice. This is useful in VR or anywhere you can't type.

- **Turn it on or off** with the **MIC** button in the top bar, the switch on the Speak page, or an optional hotkey. When it's off, nothing is loaded or listening. Turning it off also frees the memory it used.
- **Push-to-talk:** hold **F8** (changeable) while you speak, then let go. You can also choose *press to start, press to stop*. The **Hold to talk** button on the Speak page follows the same choice (click once to start, again to stop).
- **VR controller push-to-talk (SteamVR):** while SteamVR is running, a button on your VR controller works as push-to-talk too (Index, Quest / Rift, Vive, WMR and others). By default it's **clicking the left thumbstick** (left trackpad on Vive wands). To change it, click **Choose button…** under **Voice → VR controller**, or in SteamVR go to **Settings → Controllers → Manage Controller Bindings → YuriVB**. YuriVB connects by itself when SteamVR starts and never starts SteamVR on its own. The button also still does whatever the game uses it for, so pick one your game doesn't need.
- **Captions in VR:** while SteamVR is running, what you say also shows at the bottom of your VR view (grey while you talk, white while it's spoken), and hides itself a few seconds later. Turn it off under **Voice → VR captions**. It shows the same text as the pop-out, so *Show what I say in the pop-out* needs to be on.
- **Headset sound filter:** voice input ignores what's playing in your headset or speakers (game sound, other players' voices, YuriVB itself). It listens to your output and takes that sound out of the mic, like Discord's echo cancellation. It's on by default and follows your Windows default output (SteamVR switches that to your headset). If your headset sound goes to another device, choose it under **Voice → Headset sound filter → Sound to filter out**.
- **Auto listen:** switch it on with the **Auto listen** button on the Speak page (or in Voice settings) and you don't need a key at all. YuriVB starts listening when you start talking and stops after **1 second** of quiet, then says what it heard. In Voice settings:
  - **Sensitivity** sets how loud you need to be. Move it left for quieter whispers, right if it starts by itself from background noise. Whisper and watch the meter next to it: the level should go above the threshold when you talk, and stay below it when you're quiet. **Set from room noise** measures 2 seconds of quiet and picks a value for you.
  - **Stop after quiet** sets the pause that ends a sentence (1000 ms = 1 second).
  - By default it doesn't listen while YuriVB is speaking, so it can't hear itself through speakers.
- **See what you said:** the pop-out shows your words as you talk (in grey while you're still talking), then the final text while it's spoken. It pops up without taking focus from your game and hides itself a few seconds later. Press Ctrl+Enter while it's showing to open it fully and type. You can turn this off, or turn off just the live part, in Voice settings (the live part uses more of the graphics card, so turn it off if VR stutters).
- **Audio cues:** a soft blip plays in your own ears when listening starts and stops, so you know it's working without looking. It plays on your **Also play on** device, not to the people you're talking to.
- **Optional check step:** turn on *Show the text in the pop-out first* to read and fix the text before it's spoken. Press Shift+Enter to speak it.
- **Words to know:** add names and game words so they're spelled correctly.
- **Model:** *Large v3 Turbo* handles whispers best. It downloads once (about 1.6 GB) the first time you switch voice input on.
- **Graphics card:** to run voice input on an NVIDIA graphics card, click **Download speech pack (~1 GB)** in Voice settings, one time only. These are NVIDIA's own libraries. Without the speech pack, voice input runs on the processor.
- **Tips:** a headset mic close to your mouth works much better for whispers. Keep **Mic passthrough** off while using voice input. If VR stutters while YuriVB is recognising speech, set **Run on** to *Processor* and choose the *Small* model.

## Modes

| | Game mode | Idle mode |
|---|---|---|
| Voice | Windows built-in voices | AI voice (ElevenLabs, OpenAI, or Piper) |
| Weight | Lightest. No AI libraries are loaded and nothing goes over the network. | Uses more resources and needs an API key, or a Piper model file |

## Hotkeys

- **Ctrl+Enter** (works anywhere, even in a game): shows or hides the pop-out window
- **Shift+Enter** (in a YuriVB text box): reads the text aloud
- **Esc** (in the pop-out): hides it
- **Ctrl+Shift+Backspace** (works anywhere): stops speaking

You can change the global hotkeys in the **Hotkeys** tab. After speaking, the pop-out hides itself and gives focus back to your game. You can turn that off.

## Getting your own AI voice style

- **ElevenLabs:** Use *Voice Design* to describe the voice you want, or pick one from the Voice Library. Then paste your API key and the voice's **Voice ID** into the Voice tab.
- **OpenAI:** Pick a base voice, then describe the style in the **Style** box (accent, mood, pace, character).
- **Piper (free, offline):** Download a voice from the Piper voices list. You need both the `.onnx` file and its `.onnx.json` file, kept in the same folder. Then click Browse to select the `.onnx` file. Installers from the releases page include Piper.
  - **Cori voice pack (British, female):** download **`YuriVB-Voice-Cori-British-Female.zip`** from the releases page, unzip it somewhere permanent, choose *Piper (local)* and Browse to `en_GB-cori-medium.onnx`. About 63 MB, runs on any CPU. Voice of Cori Samuel (LibriVox), from NVIDIA's Hi-Fi TTS dataset, CC BY 4.0.

## Sending the voice into Discord or game chat

1. Install **VB-Audio Virtual Cable** (free).
2. In YuriVB, go to **Audio** and set **Speak into** to `CABLE Input (VB-Audio Virtual Cable)`.
3. Set **Also play on** to your headphones so you can hear the voice too.
4. In Discord or the game, set your microphone to `CABLE Output`.
5. If you also want people to hear your real voice, pick your mic under **Input** and turn on **Mic passthrough**.

## Troubleshooting

- **The pop-out doesn't appear over the game.** Set the game to **Borderless** or **Windowed fullscreen**. In *exclusive* fullscreen, Windows doesn't let any other window show on top.
- **Hotkeys don't work while the game is focused.** Check that you clicked *Yes* on the admin prompt when YuriVB opened. If you run the Python script directly (`run.bat`), it doesn't run as admin, and the status bar warns you.
- **I want the Natural Windows voices (Jenny, Aria, Guy, Sonia…).** Go to **Voice → Natural Windows voices** in the app and follow the steps there. Microsoft doesn't officially let apps use these voices, so this relies on the free NaturalVoiceSAPIAdapter add-on. A Windows update could break it at any time.
- **I want more Windows voices.** You can add them in Windows Settings under *Time & language → Speech → Add voices*. Some newer "natural" voices aren't available to apps like this one.
- **Where are settings and logs?** In `%APPDATA%\YuriVB\`. API keys are saved there as plain text.
- YuriVB uses a normal keyboard hook, the same kind Discord's push-to-talk uses. Even so, check your game's anti-cheat rules if you're unsure.

## Building from source

1. Install **Python 3.12** from python.org. During setup, tick **"Add python.exe to PATH"**.
2. Download or clone this repository and double-click **`build.bat`**. The first run takes a few minutes.
   If **Inno Setup** (the free tool that makes the installer) isn't on your PC, the script tries to install it for you.
3. When it finishes, the `installer` folder opens with **`YuriVB-Setup-<version>.exe`**.

To include the free offline AI voices (Piper and Kokoro), run `build.bat piper` from a command prompt in this folder. The installer will be bigger.

To run straight from source without installing, run `build.bat` once and then `run.bat` (it doesn't run as admin, so hotkeys may not work in admin games).

### Releasing a new version

1. Change `APP_VERSION` in `yurivb.py` and `AppVersion` in `installer.iss`.
2. Add a section for the new version at the top of **`CHANGELOG.md`**, with `### Added` and `### Fixed` lists (and `### Changed` if needed). These are the patch notes people see in the app before and after updating.
3. On GitHub, go to **Releases → Draft a new release**, create a tag such as `v1.8.2`, and click **Publish release**. GitHub Actions builds the installer on Windows, attaches it to the release, and fills in the release text from `CHANGELOG.md` (it takes about 10 minutes).
4. Everyone's YuriVB then finds the update by itself. The installer must be named `YuriVB-Setup-<version>.exe`; the workflow does this for you, using `APP_VERSION`.

## License

Copyright © 2026 Yuri. All rights reserved. You are welcome to download and use YuriVB, but please don't copy, modify or redistribute the code without permission.
