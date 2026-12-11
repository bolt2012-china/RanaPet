"""Compile the official desktop-pet sources with GCC. The old keil5 tree stays on disk."""
Import("env")
from pathlib import Path

PROJECT_DIR = Path(env["PROJECT_DIR"])
OFFICIAL = None
for _base in ("参考资料", "1779162144796820"):
    _cand = PROJECT_DIR.parent / _base / "桌面宠物代码" / "桌面宠物代码(4.2号更新)"
    if _cand.is_dir():
        OFFICIAL = _cand
        break
if OFFICIAL is None:
    OFFICIAL = PROJECT_DIR.parent / "参考资料" / "桌面宠物代码" / "桌面宠物代码(4.2号更新)"
BUILD_DIR = Path(env.subst("$BUILD_DIR"))

PIOENV = env.get("PIOENV", "genericSTM32F103C8")
USE_AI_BRIDGE = PIOENV != "official_stock"

APP_GROUPS = {
    "user": (
        [
            "User/stm32f10x_it.c",
            "Start/system_stm32f10x.c",
        ]
        if USE_AI_BRIDGE
        else [
            "User/main.c",
            "User/stm32f10x_it.c",
            "Start/system_stm32f10x.c",
        ]
    ),
    "hardware": (
        [
            "HardWare/PWM.c",
            "HardWare/Servo.c",
            "HardWare/Face_Config.c",
            "HardWare/OLED.c",
            "HardWare/OLED_Data.c",
            "HardWare/PetAction.c",
        ]
        if USE_AI_BRIDGE
        else [
            "HardWare/PWM.c",
            "HardWare/Servo.c",
            "HardWare/BlueTooth.c",
            "HardWare/Delay.c",
            "HardWare/Face_Config.c",
            "HardWare/OLED.c",
            "HardWare/OLED_Data.c",
            "HardWare/PetAction.c",
        ]
    ),
    "spl": [
        "Library/misc.c",
        "Library/stm32f10x_gpio.c",
        "Library/stm32f10x_rcc.c",
        "Library/stm32f10x_usart.c",
        "Library/stm32f10x_tim.c",
        "Library/stm32f10x_exti.c",
        "Library/stm32f10x_flash.c",
        "Library/stm32f10x_dma.c",
        "Library/stm32f10x_adc.c",
        "Library/stm32f10x_pwr.c",
        "Library/stm32f10x_bkp.c",
        "Library/stm32f10x_rtc.c",
        "Library/stm32f10x_i2c.c",
        "Library/stm32f10x_spi.c",
        "Library/stm32f10x_iwdg.c",
        "Library/stm32f10x_wwdg.c",
        "Library/stm32f10x_dbgmcu.c",
        "Library/stm32f10x_crc.c",
        "Library/stm32f10x_dac.c",
        "Library/stm32f10x_can.c",
        "Library/stm32f10x_cec.c",
        "Library/stm32f10x_fsmc.c",
        "Library/stm32f10x_sdio.c",
    ],
}

env.Append(LINKFLAGS=["-lm"])

missing = []
for group, rels in APP_GROUPS.items():
    files = []
    for rel in rels:
        path = OFFICIAL / rel
        if not path.is_file():
            missing.append(str(path))
            continue
        files.append(path)
    by_dir = {}
    for path in files:
        by_dir.setdefault(path.parent, []).append(path.name)
    for parent, names in by_dir.items():
        filt = " ".join(f"+<{name}>" for name in names)
        env.BuildSources(
            str(BUILD_DIR / "official" / group / parent.name),
            str(parent),
            src_filter=filt,
        )

if missing:
    print("[extra_script] WARNING missing sources:")
    for item in missing:
        print("  -", item)
