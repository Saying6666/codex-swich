#!/usr/bin/env python3
import argparse
import datetime as dt
import os
import re
import shutil
import sys
from pathlib import Path


HOME = Path.home()
DEFAULT_CODEX_CONFIG = HOME / ".codex" / "config.toml"
DEFAULT_CPA_CONFIG = HOME / ".config" / "cli-proxy-api" / "config.yaml"
DEFAULT_LAB_KEY_FILE = HOME / ".config" / "codex-provider-switch" / "lab-openai-api-key"
DEFAULT_LAB_BASE_URL = "http://10.176.60.8:8080"
DEFAULT_LAB_MODEL = "gpt-5.4-mini"
START = "# BEGIN managed by codex-provider-switch"
END = "# END managed by codex-provider-switch"


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


def write_private(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    os.chmod(path, 0o600)


def backup(path: Path) -> Path | None:
    if not path.exists():
        return None
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    dst = path.with_name(f"{path.name}.bak.{stamp}")
    counter = 1
    while dst.exists():
        dst = path.with_name(f"{path.name}.bak.{stamp}.{counter}")
        counter += 1
    shutil.copy2(path, dst)
    return dst


def parse_first_api_key(config_path: Path, *, required: bool) -> str | None:
    text = read_text(config_path)
    in_api_keys = False
    keys: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if re.match(r"^api-keys\s*:", line):
            in_api_keys = True
            continue
        if in_api_keys:
            if not raw.startswith((" ", "\t", "-")) and ":" in line:
                break
            m = re.match(r'^-\s*"?([^"#]+?)"?\s*(?:#.*)?$', line)
            if m:
                keys.append(m.group(1).strip())
    if not keys and required:
        raise SystemExit(f"错误：未在 {config_path} 中找到 api-keys")
    return keys[-1] if keys else None


def parse_existing_cpa_key(text: str) -> str | None:
    return parse_existing_provider_key(text, "cpa")


def parse_existing_provider_key(text: str, provider_id: str) -> str | None:
    managed = re.search(
        rf"{re.escape(START)}(?P<body>.*?){re.escape(END)}",
        text,
        re.DOTALL,
    )
    if not managed:
        return None
    provider = re.search(
        rf"^\s*\[model_providers\.{re.escape(provider_id)}\](?P<body>.*?)(?:^\s*\[|\Z)",
        managed.group("body"),
        re.MULTILINE | re.DOTALL,
    )
    if not provider:
        return None
    token = re.search(r'^\s*experimental_bearer_token\s*=\s*"([^"]+)"', provider.group("body"), re.MULTILINE)
    return token.group(1) if token else None


def read_secret_file(path: Path) -> str | None:
    if not path.exists():
        return None
    return path.read_text(encoding="utf-8").strip() or None


def read_lab_api_key(key_file: Path, existing_text: str) -> str | None:
    return (
        os.environ.get("CODEX_LAB_API_KEY")
        or read_secret_file(key_file)
        or parse_existing_provider_key(existing_text, "lab")
    )


def remove_managed_block(text: str) -> str:
    pattern = re.compile(
        rf"\n?{re.escape(START)}.*?{re.escape(END)}\n?",
        re.DOTALL,
    )
    return pattern.sub("\n", text).strip() + "\n"


def set_top_level_key(text: str, key: str, value: str) -> str:
    replacement = f'{key} = "{value}"'
    lines = text.splitlines()
    first_table = next((i for i, line in enumerate(lines) if line.lstrip().startswith("[")), len(lines))
    for i in range(first_table):
        if re.match(rf"^\s*{re.escape(key)}\s*=", lines[i]):
            lines[i] = replacement
            return "\n".join(lines).rstrip() + "\n"
    lines.insert(0, replacement)
    return "\n".join(lines).rstrip() + "\n"


def apply_common_profiles(
    text: str,
    cpa_base_url: str,
    cpa_key: str | None,
    lab_base_url: str,
    lab_key: str | None,
    lab_model: str,
) -> str:
    text = remove_managed_block(text)
    block = f"""
{START}

[profiles.official]
model_provider = "openai"
model = "gpt-5.5"

[profiles.cpa]
model_provider = "cpa"
model = "gpt-5.4-mini"

[profiles.lab]
model_provider = "lab"
model = "{lab_model}"
"""
    if cpa_key:
        block += f"""

[model_providers.cpa]
name = "CLIProxyAPI"
base_url = "{cpa_base_url}"
wire_api = "responses"
experimental_bearer_token = "{cpa_key}"
"""

    if lab_key:
        block += f"""

[model_providers.lab]
name = "实验室"
base_url = "{lab_base_url}"
wire_api = "responses"
experimental_bearer_token = "{lab_key}"
"""

    block += f"""
{END}
"""
    return text.rstrip() + "\n\n" + block.lstrip()


def ensure_profiles(
    codex_config: Path,
    cpa_config: Path,
    cpa_base_url: str,
    lab_key_file: Path,
    lab_base_url: str,
    lab_model: str,
    *,
    require_cpa: bool,
    require_lab: bool,
) -> Path | None:
    text = read_text(codex_config)
    cpa_key = parse_first_api_key(cpa_config, required=False) or parse_existing_cpa_key(text)
    lab_key = read_lab_api_key(lab_key_file, text)
    if require_cpa and not cpa_key:
        raise SystemExit(f"错误：未在 {cpa_config} 中找到 api-keys")
    if require_lab and not lab_key:
        raise SystemExit(f"错误：未在 {lab_key_file} 中找到实验室 API key，也未设置 CODEX_LAB_API_KEY")
    updated = apply_common_profiles(text, cpa_base_url, cpa_key, lab_base_url, lab_key, lab_model)
    if updated == text:
        return None
    bak = backup(codex_config)
    write_private(codex_config, updated)
    return bak


def set_default(mode: str, codex_config: Path, lab_model: str) -> Path | None:
    text = read_text(codex_config)
    updated = text
    if mode == "cpa":
        updated = set_top_level_key(updated, "model_provider", "cpa")
        updated = set_top_level_key(updated, "model", "gpt-5.4-mini")
    elif mode == "lab":
        updated = set_top_level_key(updated, "model_provider", "lab")
        updated = set_top_level_key(updated, "model", lab_model)
    elif mode == "official":
        updated = set_top_level_key(updated, "model_provider", "openai")
        updated = set_top_level_key(updated, "model", "gpt-5.5")
    else:
        raise SystemExit(f"错误：不支持的模式 {mode}")
    if updated == text:
        return None
    bak = backup(codex_config)
    write_private(codex_config, updated)
    return bak


def print_usage(mode: str | None = None) -> None:
    commands = {
        "cpa": 'codex --profile cpa',
        "lab": 'codex --profile lab',
        "official": 'codex --profile official',
    }
    if mode in commands:
        print(f"使用下面的命令以 {mode} 启动，不修改全局默认配置：")
        print(commands[mode])
        return
    print("每次使用时选择一个命令启动，不修改全局默认配置：")
    for name, command in commands.items():
        print(f"{name}: {command}")


def configure(
    mode: str,
    codex_config: Path,
    cpa_config: Path,
    cpa_base_url: str,
    lab_key_file: Path,
    lab_base_url: str,
    lab_model: str,
    *,
    set_default_provider: bool,
) -> None:
    if set_default_provider and mode == "setup":
        raise SystemExit("错误：--set-default 只支持 cpa、lab 或 official")
    require_cpa = mode in {"cpa", "setup"}
    require_lab = mode in {"lab", "setup"}
    bak = ensure_profiles(
        codex_config,
        cpa_config,
        cpa_base_url,
        lab_key_file,
        lab_base_url,
        lab_model,
        require_cpa=require_cpa,
        require_lab=require_lab,
    )
    print(f"已配置 Codex profiles：{codex_config}")
    if bak:
        print(f"备份：{bak}")
    print_usage(None if mode == "setup" else mode)

    if set_default_provider:
        default_bak = set_default(mode, codex_config, lab_model)
        print(f"已将全局默认 provider 切换为：{mode}")
        if default_bak:
            print(f"全局默认切换前备份：{default_bak}")


def switch(
    mode: str,
    codex_config: Path,
    cpa_config: Path,
    cpa_base_url: str,
    lab_key_file: Path,
    lab_base_url: str,
    lab_model: str,
) -> None:
    text = read_text(codex_config)
    cpa_key = parse_first_api_key(cpa_config, required=False) or parse_existing_cpa_key(text)
    lab_key = read_lab_api_key(lab_key_file, text)
    if mode == "cpa" and not cpa_key:
        raise SystemExit(f"错误：未在 {cpa_config} 中找到 api-keys")
    if mode == "lab" and not lab_key:
        raise SystemExit(f"错误：未在 {lab_key_file} 中找到实验室 API key，也未设置 CODEX_LAB_API_KEY")
    bak = backup(codex_config)
    text = apply_common_profiles(text, cpa_base_url, cpa_key, lab_base_url, lab_key, lab_model)
    if mode == "cpa":
        text = set_top_level_key(text, "model_provider", "cpa")
        text = set_top_level_key(text, "model", "gpt-5.4-mini")
    elif mode == "lab":
        text = set_top_level_key(text, "model_provider", "lab")
        text = set_top_level_key(text, "model", lab_model)
    elif mode == "official":
        text = set_top_level_key(text, "model_provider", "openai")
        text = set_top_level_key(text, "model", "gpt-5.5")
    else:
        raise SystemExit(f"错误：不支持的模式 {mode}")
    write_private(codex_config, text)
    print(f"已切换 Codex provider 为：{mode}")
    print(f"配置文件：{codex_config}")
    if bak:
        print(f"备份：{bak}")


def status(codex_config: Path) -> None:
    text = read_text(codex_config)
    provider = re.search(r"^model_provider\s*=\s*\"?([^\"\n]+)\"?", text, re.MULTILINE)
    model = re.search(r"^model\s*=\s*\"?([^\"\n]+)\"?", text, re.MULTILINE)
    has_cpa = "[model_providers.cpa]" in text
    has_lab = "[model_providers.lab]" in text
    has_profiles = "[profiles.cpa]" in text and "[profiles.lab]" in text and "[profiles.official]" in text
    print(f"配置文件：{codex_config}")
    print(f"当前全局 model_provider：{provider.group(1).strip() if provider else '未设置'}")
    print(f"当前全局 model：{model.group(1).strip() if model else '未设置'}")
    print(f"是否已配置托管 profiles：{'是' if has_profiles else '否'}")
    print(f"是否已配置 CPA provider：{'是' if has_cpa else '否'}")
    print(f"是否已配置实验室 provider：{'是' if has_lab else '否'}")


def start_codex(
    profile: str,
    codex_config: Path,
    cpa_config: Path,
    cpa_base_url: str,
    lab_key_file: Path,
    lab_base_url: str,
    lab_model: str,
) -> None:
    ensure_profiles(
        codex_config,
        cpa_config,
        cpa_base_url,
        lab_key_file,
        lab_base_url,
        lab_model,
        require_cpa=profile == "cpa",
        require_lab=profile == "lab",
    )
    codex = shutil.which("codex")
    command = ["codex", "--profile", profile]
    if not codex:
        print("PATH 中未找到 codex 可执行文件。请手动运行：")
        print(" ".join(command))
        raise SystemExit(1)
    os.execvp(codex, command)


def prompt_choice() -> str:
    print()
    print("Codex provider 选择菜单")
    print("1) 使用 CPA profile 启动 Codex（安全，不修改全局默认）")
    print("2) 使用实验室 profile 启动 Codex（安全，不修改全局默认）")
    print("3) 使用官方 profile 启动 Codex（安全，不修改全局默认）")
    print("4) 仅配置/更新 profiles")
    print("5) 将全局默认切换为 CPA")
    print("6) 将全局默认切换为实验室")
    print("7) 将全局默认切换为官方")
    print("8) 查看当前状态")
    print("0) 退出")
    return input("请选择：").strip()


def menu(
    codex_config: Path,
    cpa_config: Path,
    cpa_base_url: str,
    lab_key_file: Path,
    lab_base_url: str,
    lab_model: str,
) -> None:
    if not sys.stdin.isatty():
        print_usage()
        return

    while True:
        choice = prompt_choice()
        if choice == "1":
            start_codex("cpa", codex_config, cpa_config, cpa_base_url, lab_key_file, lab_base_url, lab_model)
        elif choice == "2":
            start_codex("lab", codex_config, cpa_config, cpa_base_url, lab_key_file, lab_base_url, lab_model)
        elif choice == "3":
            start_codex("official", codex_config, cpa_config, cpa_base_url, lab_key_file, lab_base_url, lab_model)
        elif choice == "4":
            configure("setup", codex_config, cpa_config, cpa_base_url, lab_key_file, lab_base_url, lab_model, set_default_provider=False)
        elif choice == "5":
            configure("cpa", codex_config, cpa_config, cpa_base_url, lab_key_file, lab_base_url, lab_model, set_default_provider=True)
        elif choice == "6":
            configure("lab", codex_config, cpa_config, cpa_base_url, lab_key_file, lab_base_url, lab_model, set_default_provider=True)
        elif choice == "7":
            configure("official", codex_config, cpa_config, cpa_base_url, lab_key_file, lab_base_url, lab_model, set_default_provider=True)
        elif choice == "8":
            status(codex_config)
        elif choice in {"0", "q", "quit", "exit"}:
            return
        else:
            print("无效选择。")


def main() -> None:
    parser = argparse.ArgumentParser(description="配置 Codex CLI 的 CPA、实验室和官方 provider profiles。")
    parser.add_argument("mode", nargs="?", default="menu", choices=["menu", "cpa", "lab", "official", "setup", "status", "commands"])
    parser.add_argument("--codex-config", default=str(DEFAULT_CODEX_CONFIG))
    parser.add_argument("--cpa-config", default=str(DEFAULT_CPA_CONFIG))
    parser.add_argument("--cpa-base-url", default="http://127.0.0.1:8317/v1")
    parser.add_argument("--lab-key-file", default=str(DEFAULT_LAB_KEY_FILE))
    parser.add_argument("--lab-base-url", default=DEFAULT_LAB_BASE_URL)
    parser.add_argument("--lab-model", default=DEFAULT_LAB_MODEL)
    parser.add_argument(
        "--set-default",
        action="store_true",
        help="同时修改顶层 model_provider/model。除非需要切换全局默认，否则不要使用。",
    )
    parser.add_argument(
        "--legacy-switch",
        action="store_true",
        help="兼容旧行为：立即切换全局默认 provider。",
    )
    args = parser.parse_args()

    codex_config = Path(args.codex_config).expanduser()
    cpa_config = Path(args.cpa_config).expanduser()
    lab_key_file = Path(args.lab_key_file).expanduser()

    if args.mode == "menu":
        menu(codex_config, cpa_config, args.cpa_base_url, lab_key_file, args.lab_base_url, args.lab_model)
    elif args.mode == "status":
        status(codex_config)
    elif args.mode == "commands":
        print_usage()
    elif args.legacy_switch:
        if args.mode == "setup":
            raise SystemExit("错误：--legacy-switch 只支持 cpa、lab 或 official")
        switch(args.mode, codex_config, cpa_config, args.cpa_base_url, lab_key_file, args.lab_base_url, args.lab_model)
    else:
        configure(
            args.mode,
            codex_config,
            cpa_config,
            args.cpa_base_url,
            lab_key_file,
            args.lab_base_url,
            args.lab_model,
            set_default_provider=args.set_default,
        )


if __name__ == "__main__":
    main()
