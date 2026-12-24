# Contributing

Thanks for contributing to **Anti-AFK**.

## Local Setup

```bash
git clone https://github.com/bepaal78-jpg/anti-afk.git
cd anti-afk
```

No external runtime dependencies are required — only Python 3.10+ (stdlib `tkinter` on Windows for the GUI).

## Checks Before Opening a PR

```bash
python -m compileall -q anti_afk.py input_sim.py overlay.py ui_widgets.py tests
python -m unittest discover -s tests -v
```

## Pull Requests

- Keep changes small and focused.
- Add or update unit tests in `tests/` for behavior changes.
- Preserve zero external runtime dependencies.
- Never commit secrets, personal paths, `config.json`, or `__pycache__/`.
- Never use real OS `SendInput` calls inside automated tests (use `KeySender(dry_run=True)` or mocks).
