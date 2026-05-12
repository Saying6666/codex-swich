# Codex Provider Switch

Codex skill for switching Codex CLI between official OpenAI/ChatGPT, local CLIProxyAPI, and an OpenAI-compatible lab endpoint.

## Files

- `SKILL.md`: Codex skill instructions.
- `scripts/switch-codex-provider.py`: CLI helper for configuring and launching Codex profiles.
- `agents/openai.yaml`: Optional agent metadata.

## Commands

The script supports:

```bash
scripts/switch-codex-provider.py
scripts/switch-codex-provider.py cpa
scripts/switch-codex-provider.py lab
scripts/switch-codex-provider.py official
scripts/switch-codex-provider.py setup
scripts/switch-codex-provider.py status
scripts/switch-codex-provider.py commands
```

By default, it configures profiles and prints `codex --profile ...` commands instead of changing the global Codex default provider.

## Install

Place this directory under:

```bash
~/.codex/skills/codex-provider-switch
```

Optional convenience links:

```bash
ln -sf ~/.codex/skills/codex-provider-switch/scripts/switch-codex-provider.py ~/.local/bin/codex-provider
ln -sf ~/.codex/skills/codex-provider-switch/scripts/switch-codex-provider.py ~/.local/bin/codex-switch
ln -sf ~/.codex/skills/codex-provider-switch/scripts/switch-codex-provider.py ~/.local/bin/codex-swich
```
