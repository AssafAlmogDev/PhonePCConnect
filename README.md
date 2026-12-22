# PhonePCConnect – control your PC from your Android phone
kofi: [Donate Here](https://ko-fi.com/asafusa553))
**Free, open-source remote desktop for Windows and Android over your own Wi-Fi.** See your PC screen live on your phone, use the
phone as a touchpad mouse and keyboard, and hear the PC's sound. No account, no cloud, no ads.

### [⬇ Download the latest version](../../releases/latest)

| | File | Needs |
|---|---|---|
| 💻 PC | [**PCRemote.exe**](../../releases/latest/download/PCRemote.exe) | Windows 10 or 11, 64-bit |
| 📱 Phone | [**PCRemote.apk**](../../releases/latest/download/PCRemote.apk) | Android 8 or newer |

You need both. In Windows and on the phone the app is called **PC Remote**.

<p>
<img src="docs/phone.png" width="200" alt="Android app that finds the Windows PC on Wi-Fi">
<img src="docs/phone-pairing.png" width="200" alt="Pairing code on the phone, with touchpad and keyboard keys">
<img src="docs/phone-settings.png" width="200" alt="Remote mouse settings on the phone: pointer speed, size, scroll speed">
</p>
<img src="docs/pc.png" width="610" alt="PC Remote window on Windows with permissions for each phone and advanced settings">

## What it does

- **Live PC screen on the phone**: H.264, up to 60 pictures per second, gets lighter by itself on slow Wi-Fi
- **Finds the PC by itself**: no IP address to type
- **Mouse mode**, like Moonlight: slide anywhere to move the pointer, tap anywhere to click. The pointer is drawn on the phone, so it
  reacts at once and is never under your finger. Or switch to **Touch mode** and tap the thing itself
- **Phone keyboard types on the PC**: every language, Hebrew and emoji too, plus Esc, Tab, Ctrl, Alt, Shift, Win, Del and arrows
- **PC sound on the phone**, volume and play/pause keys
- **Copy and paste** text between phone and PC
- **You are in control**: permissions for each phone, pairing by code, everything encrypted

## Start

1. **PC:** open `PCRemote.exe`. It is not signed, so Windows may warn: *More info > Run anyway*. If the firewall asks, *Allow* on private networks.
2. **Phone:** install `PCRemote.apk` (allow "install unknown apps" if asked), open it and tap your PC. Both must be on the same Wi-Fi.
3. The phone shows 6 digits: type them on the PC. Tick *Don't ask this phone again* if you want to skip this next time.
   Minimising the app or locking the phone keeps the session: the code is only asked again after you leave (Back twice or ✕).

## On the phone

| Do this | Mouse mode (normal) | Touch mode |
|---|---|---|
| Slide one finger | Move the pointer | Move the zoomed picture |
| Tap | Click at the pointer | Click there |
| Two quick taps | Double click | Double click |
| Hold, let go | Right click | Right click |
| Hold, then move | Drag / select | Drag / select |
| Two fingers | Scroll | Scroll |
| Pinch | Zoom | Zoom |
| Back twice, or ✕ | Disconnect | Disconnect |

Ctrl, Alt and Shift stay on for the next key or click. Win opens Start; hold it to combine (Win + D). *Copy* presses Ctrl+C and brings
the text to the phone, *Paste* puts the phone's copied text on the PC. In games that hide the pointer, sliding sends plain mouse movement.

**Settings:** pointer speed and size, scroll speed and direction, how long a hold is, vibration, sound, and which keys to show.

## On the PC

Every phone in the list has its own **⚙ gear**: never ask this phone for a code, see the screen, use the mouse, type, copy and paste,
hear the sound, rename, remove.

<img src="docs/pc-phone.png" width="340" alt="Settings of one phone: never ask for a code, and what it may do on the PC">

**Advanced settings:**
- **Pairing:** a new code each time (4 to 20 long, digits or letters too), your own code with any characters, or no code and just an *Allow* button
- Stop new phones from pairing, hide the "phone connected" label, start with Windows
- Your own resolution, data limit and sharpness (choose *Custom* under Picture)

## If something is wrong

- **PC not showing up?** Allow PCRemote in Windows Firewall, avoid guest Wi-Fi ("client isolation"), or tap *Type its address* on the phone.
- **Slow?** The PC window shows pictures per second and the delay to the phone. Use 5 GHz Wi-Fi, or *Low (720p)*.
- **Can't click something?** Windows blocks remote input on the lock screen and on permission (UAC) prompts, and in programs running as
  administrator unless PCRemote.exe also runs as administrator.
- Copy-protected video (Netflix etc.) is black. Works on your own network only, not over the internet.
- The PC writes what happens to `%APPDATA%\PCRemote\log.txt`.

## Security

Every connection uses a fresh P-256 key exchange and AES-256-GCM. The pairing code is worked out from both sides' keys, so somebody
in the middle would show up as a different code; your own code is checked with SRP-6a, so it can't be guessed by listening, and wrong
tries get slower and slower. Only home-network addresses are accepted. Keys are kept encrypted for your Windows user, and in the phone
app's private storage. "No code" mode is the weakest: anyone on your Wi-Fi can ask, and one click on *Allow* lets them in.

A phone that may connect without the code can control the PC for whoever holds it: remove a lost phone in the PC window.
This is a hobby project and has not had an outside security review.

## Tested, and not tested

Tested automatically on Windows 10 with the phone's real network code: finding the PC, all pairing modes, streaming (1080p, about 59
pictures per second), clicks, scrolling, typing, copy and paste, sound, permissions, reconnecting. The gestures and screens were tested in a
simulated Android. **Not much tested yet on real phones:** pointer feel, sound sync, Wi-Fi delay, different makers' keyboards, games.
Problems and ideas: please [open an issue](../../issues).

## Build it yourself

- **PC:** `pc\build.bat` (Python 3.10+). Test without disturbing you: `pc\venv\Scripts\python pc\test_quiet.py <java classpath>`.
  `test_e2e.py` does real clicks in its own test window.
- **Phone:** JDK 17 and Android SDK 35, `sdk.dir=...` in `android/local.properties`, then `cd android && ./gradlew assembleRelease testReleaseUnitTest`.

```
pc/       Windows app (Python, PyQt5, DXGI capture, x264, WASAPI sound)
android/  Phone app (Kotlin, MediaCodec, no other libraries)
```

## License

GPL-3.0, see [LICENSE](LICENSE). The `.exe` also contains PyQt5 (GPL) and FFmpeg/x264 (GPL, through PyAV).

<sub>Also known as: phone as mouse and keyboard, remote mouse, wireless touchpad, screen mirroring PC to Android, Wi-Fi remote control for
Windows, LAN remote desktop, Moonlight / TeamViewer / AnyDesk alternative for home use.</sub>
