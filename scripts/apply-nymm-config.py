#!/usr/bin/env python3
"""Apply NYMM Remote Support branding assets and self-hosted server defaults before building.

Usage:
  python3 scripts/apply-nymm-config.py [--target .] [--overlay /path/to/nymm-repo]

What it does:
  1. If --overlay is provided, copies all NYMM branding icons/logos from the
     overlay repository into the target RustDesk source tree.
  2. Patches libs/hbb_common/src/config.rs:
     - APP_NAME -> "NYMM Remote Support"
     - RENDEZVOUS_SERVERS -> &["rustdesk.nymmprojects.co.za"]
     - RS_PUB_KEY -> "GJwXpLTZQnQaDghFCcFeGYphdESaCPV7yC474dGL02Y="
     - DEFAULT_SETTINGS -> pre-populated with custom-rendezvous-server and key
       (Relay server and API server intentionally left blank)
  3. Patches flutter/windows/runner/main.cpp:
     - app_name -> L"NYMM Remote Support"
  4. Patches flutter/android/app/src/main/AndroidManifest.xml:
     - android:label -> "NYMM Remote Support"

Fails loudly if any expected pattern is missing so a build can never silently
ship pointing at public rustdesk.com servers.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
from pathlib import Path

APP_NAME = os.environ.get("NYMM_APP_NAME", "NYMM Remote Support")
ID_SERVER = os.environ.get("NYMM_ID_SERVER", "rustdesk.nymmprojects.co.za")
PUB_KEY = os.environ.get(
    "NYMM_PUB_KEY", "GJwXpLTZQnQaDghFCcFeGYphdESaCPV7yC474dGL02Y="
)

BRANDING_PATHS = [
    "flutter/assets/logo.png",
    "flutter/assets/logo_dark.png",
    "flutter/assets/logo_light.png",
    "flutter/windows/runner/resources/app_icon.ico",
    "flutter/macos/Runner/AppIcon.icns",
    "flutter/android/app/src/main/res/mipmap-hdpi",
    "flutter/android/app/src/main/res/mipmap-mdpi",
    "flutter/android/app/src/main/res/mipmap-xhdpi",
    "flutter/android/app/src/main/res/mipmap-xxhdpi",
    "flutter/android/app/src/main/res/mipmap-xxxhdpi",
    "libs/portable/src/res/label.png",
    "res/128x128.png",
    "res/128x128@2x.png",
    "res/32x32.png",
    "res/64x64.png",
    "res/icon.ico",
    "res/icon.png",
    "res/tray-icon.ico",
    "res/mac-icon.png",
    "res/mac-tray-dark-x2.png",
    "res/mac-tray-light-x2.png",
]


def copy_overlay(overlay_root: Path, target_root: Path) -> None:
    copied = 0
    for rel in BRANDING_PATHS:
        src = overlay_root / rel
        dst = target_root / rel
        if not src.exists():
            raise RuntimeError(f"Missing branding asset in overlay: {src}")
        if src.is_dir():
            dst.mkdir(parents=True, exist_ok=True)
            for item in src.iterdir():
                if item.is_file():
                    shutil.copy2(item, dst / item.name)
                    copied += 1
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            copied += 1
    print(f"Copied {copied} NYMM branding asset(s) from {overlay_root} into {target_root}")


def replace_once(content: str, pattern: str, replacement: str, label: str) -> str:
    new_content, count = re.subn(pattern, replacement, content, count=1, flags=re.MULTILINE)
    if count != 1:
        raise RuntimeError(f"Expected 1 match for {label}, found {count}")
    return new_content


def patch_hbb_common(root: Path) -> None:
    cfg_path = root / "libs" / "hbb_common" / "src" / "config.rs"
    if not cfg_path.is_file():
        raise RuntimeError(f"Missing submodule file: {cfg_path}")

    content = cfg_path.read_text(encoding="utf-8")

    # 1. APP_NAME
    if f'RwLock::new("{APP_NAME}".to_owned())' not in content:
        content = replace_once(
            content,
            r'pub static ref APP_NAME: RwLock<String> = RwLock::new\("[^"]*"\.to_owned\(\)\);',
            f'pub static ref APP_NAME: RwLock<String> = RwLock::new("{APP_NAME}".to_owned());',
            "APP_NAME",
        )

    # 2. DEFAULT_SETTINGS (pre-populates Settings -> Network -> ID/Relay server)
    default_settings_block = (
        "pub static ref DEFAULT_SETTINGS: RwLock<HashMap<String, String>> = "
        "RwLock::new(HashMap::from([\n"
        '        ("custom-rendezvous-server".to_owned(), RENDEZVOUS_SERVERS[0].to_owned()),\n'
        '        ("key".to_owned(), RS_PUB_KEY.to_owned()),\n'
        "    ]));"
    )
    if '"custom-rendezvous-server".to_owned(), RENDEZVOUS_SERVERS[0].to_owned()' not in content:
        content = replace_once(
            content,
            r"pub static ref DEFAULT_SETTINGS: RwLock<HashMap<String, String>> = Default::default\(\);",
            default_settings_block,
            "DEFAULT_SETTINGS",
        )

    # 3. RENDEZVOUS_SERVERS
    if f'&["{ID_SERVER}"]' not in content:
        content = replace_once(
            content,
            r"pub const RENDEZVOUS_SERVERS: &\[&str\] = &\[[^\]]*\];",
            f'pub const RENDEZVOUS_SERVERS: &[&str] = &["{ID_SERVER}"];',
            "RENDEZVOUS_SERVERS",
        )

    # 4. RS_PUB_KEY
    if f'RS_PUB_KEY: &str = "{PUB_KEY}"' not in content:
        content = replace_once(
            content,
            r'pub const RS_PUB_KEY: &str = "[^"]*";',
            f'pub const RS_PUB_KEY: &str = "{PUB_KEY}";',
            "RS_PUB_KEY",
        )

    # Final verification assertions
    for expected in (
        f'APP_NAME: RwLock<String> = RwLock::new("{APP_NAME}".to_owned());',
        f'RENDEZVOUS_SERVERS: &[&str] = &["{ID_SERVER}"];',
        f'RS_PUB_KEY: &str = "{PUB_KEY}";',
        '("custom-rendezvous-server".to_owned(), RENDEZVOUS_SERVERS[0].to_owned())',
        '("key".to_owned(), RS_PUB_KEY.to_owned())',
    ):
        if expected not in content:
            raise RuntimeError(f"Post-patch verification failed for: {expected}")

    cfg_path.write_text(content, encoding="utf-8", newline="\n")
    print(f"Patched {cfg_path} (APP_NAME={APP_NAME!r}, ID_SERVER={ID_SERVER!r})")


def patch_windows_main(root: Path) -> None:
    main_cpp = root / "flutter" / "windows" / "runner" / "main.cpp"
    if not main_cpp.is_file():
        return
    content = main_cpp.read_text(encoding="utf-8")
    target = f'std::wstring app_name = L"{APP_NAME}";'
    if target not in content:
        content = replace_once(
            content,
            r'std::wstring app_name = L"[^"]*";',
            target,
            "Windows runner app_name",
        )
        main_cpp.write_text(content, encoding="utf-8", newline="\n")
        print(f"Patched {main_cpp}")


def patch_android_manifest(root: Path) -> None:
    manifest = root / "flutter" / "android" / "app" / "src" / "main" / "AndroidManifest.xml"
    if not manifest.is_file():
        return
    content = manifest.read_text(encoding="utf-8")
    target = f'android:label="{APP_NAME}"'
    if target not in content:
        content = replace_once(
            content,
            r'android:label="RustDesk"',
            target,
            "AndroidManifest android:label",
        )
        manifest.write_text(content, encoding="utf-8", newline="\n")
        print(f"Patched {manifest}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", default=".", help="Target RustDesk source tree")
    parser.add_argument("--overlay", default="", help="Optional NYMM overlay repo directory")
    args = parser.parse_args()

    target = Path(args.target).resolve()
    if args.overlay:
        overlay = Path(args.overlay).resolve()
        if overlay != target:
            copy_overlay(overlay, target)

    patch_hbb_common(target)
    patch_windows_main(target)
    patch_android_manifest(target)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"::error::apply-nymm-config failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
