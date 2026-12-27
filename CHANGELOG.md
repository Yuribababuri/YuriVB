# YuriVB patch notes

Each version lists what was **added** (new things), what was **changed**, and what was **fixed**.
YuriVB shows these notes before it updates, and again after the update finishes.
When you publish a release, write the next version's notes here first.

## 1.9.8

### Changed
- **New soundboard look.** Folders are now a sidebar of letter tiles with a count of the sounds in each one, and sounds are a compact numbered list showing the name, length and hotkey, so many more fit on screen.
- **Double-click a sound to play it**, or select it and press **Enter**. Playing, setting a key, volume, trimming, renaming, moving and removing are in the strip under the list, and most are in the right-click menu too.
- The soundboard's options are now under the **Options** button at the top.

### Added
- **A key that stops all sounds.** Set it under **Soundboard → Options**, or in **Settings → Hotkeys**. It stops the soundboard but leaves speech alone.
- **One sound at a time.** Turn it on under **Soundboard → Options** and playing a sound cuts off the current one. Pressing the same sound's key again starts it from the beginning.
- **Tile colours.** Right-click a folder and choose **Tile colour**. Tiles use the YuriVB logo's magenta-to-seafoam gradient by default.

### Fixed
- **Sound keys now work while you're moving.** Holding other keys, like W, A, S, D, Shift or Ctrl, no longer blocks a sound's key. If you use both F1 and Ctrl+F1, Ctrl+F1 only plays its own sound. The pop-out, stop and voice input hotkeys also work while you hold ordinary keys.
- Holding a sound's key down no longer restarts it over and over.
- Adding several sounds at once now copies every file into YuriVB. Before, only the first was sure to be copied, so the others could stop working if you moved or deleted the originals.

## 1.9.7

### Fixed
- **Voice input no longer gets stuck on noises.** Now and then a cough, laugh or buzz made Whisper write the same sound over and over ("Barararara…"), which could hold up voice input for several seconds and spoke nonsense. YuriVB now stops it after a sensible length for how long you talked, so those takes finish quickly.
- **Live text while you talk is quicker,** so it never makes you wait for your final words.
- YuriVB no longer says "Names and words" when it didn't hear anything.

## 1.9.6

### Added
- **Kokoro, a more natural offline AI voice.** Choose **Kokoro (local)** in the Voice tab for voices that sound much more human than Piper, still free and with no internet needed. Pick **Bella** for a cute, lively voice, or one of the others, and slide **Speed** to make her bouncier.
- Get the voice from the **YuriVB Bella voice pack**: unzip it, click **Browse**, and pick `kokoro-v1.0.onnx`.

## 1.9.5

### Added
- **Balanced soundboard volumes.** YuriVB now measures how loud each sound is and plays them all at the same level, so quiet clips are turned up to match the loud ones (and very loud ones are turned down). Loud peaks are smoothed instead of crackling. Each sound's volume slider and the master volume still work on top of that. It's on by default; turn it off under **Soundboard → Options → Balance sound volumes**.
- **Trim sounds.** Click the scissors button on any sound to cut off the start or end. Drag the handles over the waveform (or type the times), press **Preview** to hear it, then **Save**. The original file isn't changed, so you can always widen it again or click **Use whole sound**.

## 1.9.4

### Changed
- **The VR caption now matches your theme.** It uses the same colours, outline and font as the pop-out, so it changes with your theme, including the secret ones. If your pop-out is very see-through, the VR caption stays a little more solid so it's easy to read in the headset.

## 1.9.3

### Fixed
- **Captions in VR now keep working in Idle mode.** Once a Piper voice had spoken, SteamVR stopped accepting new captions, so the caption box vanished from VR. YuriVB now hands each caption to SteamVR as a small picture file, which avoids the problem.

## 1.9.2

### Added
- **Captions in VR.** What you say now shows at the bottom of your VR view while SteamVR is running: grey while you're still talking, then white while it's spoken. It floats just below your eye line, follows your head, and hides itself a few seconds later, the same as the pop-out on your monitor.
- Turn it on or off under **Voice → VR captions**. It uses the same text as the pop-out, so **Show what I say in the pop-out** needs to be on too.

## 1.9.1

### Added
- **Headset sound filter for voice input.** Voice input no longer picks up what's playing in your headset or speakers: game sound, other people's voices, music, or YuriVB itself. YuriVB listens to what your PC is playing and takes that same sound out of your microphone, like Discord's echo cancellation. Your own voice and whispers still come through.
- It's on by default. Find it under **Voice → Headset sound filter**. It follows your Windows default output, which SteamVR switches to your headset. If your headset sound goes somewhere else, pick that device under **Sound to filter out**.

## 1.9.0

### Added
- **VR controller push-to-talk (SteamVR).** Press a button on your VR controller to talk, instead of a keyboard key. It works with Valve Index, Quest / Rift, Vive, Windows Mixed Reality and other SteamVR controllers.
- The default button is **clicking the left thumbstick** (the left trackpad on Vive wands). To pick a different button, go to **Voice → VR controller → Choose button…** while SteamVR is running, or in SteamVR open **Settings → Controllers → Manage Controller Bindings → YuriVB**.
- It follows your push-to-talk style (hold to talk, or press to start and press to stop), and your keyboard key and Auto listen keep working alongside it.
- YuriVB connects to SteamVR by itself whenever SteamVR is running and voice input is on. It never starts SteamVR, and works as before on PCs without VR. You can turn it off in **Voice → VR controller**.

## 1.8.3

### Added
- **Free offline AI voice built in.** The installer now includes Piper, so offline AI voices work without an API key or a special build.
- **Cori voice pack (British, female).** Download `YuriVB-Voice-Cori-British-Female.zip` from this release, unzip it somewhere permanent, then in the **Voice** tab choose **Piper (local)** and Browse to `en_GB-cori-medium.onnx`. It's about 63 MB and runs on any PC. Voice of Cori Samuel (LibriVox), from NVIDIA's Hi-Fi TTS dataset, CC BY 4.0.

## 1.8.2

### Added
- **Self-updater.** YuriVB can now update itself from its GitHub page. Go to **Settings → Updates** and click **Check for updates**, or let it check on its own about once a day.
- When a new version is out, an **UPDATE** button appears in the title bar. Click it to read what's new, then update with one click. YuriVB downloads the installer, checks that it arrived safely, closes, updates and opens again by itself.
- Your settings, sounds, voices and speech models are kept when you update.
- **Patch notes** like these, split into Added and Fixed. You'll see them before you update, and a "What's new" window appears after an update. All past notes are under **Settings → Updates → Patch notes**.
- A **Skip this version** option, if you'd rather not take a particular update.

### Changed
- Automatic update checks only happen in **idle mode**, so game mode still never uses the internet.

## 1.8.1

### Added
- What you say now shows in the pop-out: live text while you're talking, then the final text while it's spoken. It shows over your game without taking focus away from it.
- Options for this under Voice → Voice input: "Show what I say in the pop-out" and "Update that text live while I'm still talking".

## 1.8.0

### Added
- **Auto listen:** listening starts when you talk and stops after a pause, then your words are spoken. It's tuned for whispers.
- A sensitivity setting with a live mic level meter, and **Set from room noise** to set it for you.
- A setting for how long a pause ends a take.
- An option so auto listen doesn't hear YuriVB itself while it's speaking.

### Fixed
- In press-to-start mode, the talk button on the Speak page now works the same way as the key (it used to always act as hold-to-talk).
- If a key release got lost (some VR and macro tools never send one), the next press of the push-to-talk key no longer gets stuck.
- Changing the push-to-talk key no longer leaves an old key hook behind.

## 1.7.1

### Changed
- The Christmas theme is much more festive: red bars with gold trim, candy-cane sliders and falling snow behind the pages.

## 1.7.0

### Added
- 10 more secret themes, each unlocked by a code you can guess from its hint.
- Free Christmas and Halloween themes.
- Themes can now have their own fonts and title decorations.

## 1.6.0

### Added
- The secret YuriVB Aurora theme, unlocked by a special code.

## 1.5.2

### Fixed
- The app icon now shows on YuriVB.exe (it used to show as a blank page).
- Windows refreshes its icon cache after a build, so the new icon appears straight away.

## 1.5.1

### Changed
- New app icon: a magenta-to-seafoam gradient with a "Y" mouth and sound waves.

## 1.5.0

### Added
- **Voice input (speech to text):** whisper into your mic and YuriVB speaks your words, using Whisper on your own PC.
- Push-to-talk (hold, or press to start and stop), soft blips when listening starts and stops.
- A one-time speech pack download so voice input can use an NVIDIA graphics card.

## 1.4.0

### Added
- Soundboard folders.

## 1.3.0

### Added
- **Soundboard:** play sounds with global key bindings, mixed with speech, with per-sound and master volume.

## 1.2.0

### Added
- Natural Windows voices (through NaturalVoiceSAPIAdapter), a searchable voice list and a Refresh button.

## 1.1.0

### Changed
- A brand-new look in the Windows 11 style: custom title bar with tabs, themes, a highlight colour of your choice, a see-through pop-out, and a see-through window option for game mode.

## 1.0.1

### Fixed
- No sound after the first line on some audio devices.

## 1.0.0

### Added
- First version: game mode (Windows voices) and idle mode (AI voices), the pop-out over games, hotkeys, output device choice and mic passthrough.
