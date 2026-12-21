# Noah

[Русский](README.md) · [License](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md) · [Release checklist](docs/RELEASE_CHECKLIST.md)

Noah is a desktop assistant for chatting with local models and using local tools. Changes in this repository are not automatically included in an installed EXE.

Start Ollama or llama.cpp, select the engine and server address under **Settings → Local Brain**, then refresh the model list. That list comes from the server; GGUF files on disk do not automatically become Ollama models.

**Model recommendations and speed estimates** looks for external `llmfit` **1.1.26** next to the app, in `tools`, or on `PATH`. Running it requires confirmation. Without llmfit, you can still select models listed by the local server. With it, estimates are sorted by predicted generation speed among the returned candidates. These are not benchmarks, download availability is not verified, and Noah does not automatically download or change models. llmfit and model weights are not bundled by default.

See the [avatar gallery guide](docs/AVATARS.md) for built-in 3D avatars such as `android` and `aria-3d` and local GLB/VRM import. Support drafts stay local unless the operator sets `NOAH_SUPPORT_EMAIL` and configures delivery. Automatic error reports and log attachment are off by default.

From PowerShell in the repository root, using Python 3.12 with working `pip`:

```powershell
python -m pip install -r requirements.txt pyinstaller pyflakes
python .\scripts\prepare_release.py --check
python .\scripts\build_exe.py
```

Stop on errors. Launch `dist\Noah\Noah.exe` in its complete directory, or run `python .\run_noah.py` from source. For an installer, install Inno Setup 6 and pass `--require-installer`. Android, remote access and external services require separate configuration and verification.

Noah's code uses the **Noah Personal Non-Commercial License**. Third-party components have their own terms; see the notices and release checklist before distributing any artifact.
