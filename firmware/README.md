# firmware — PlatformIO 工程

```bash
cd firmware
pio run              # 编译（已验证通过）
pio run -t upload    # ST-Link 烧录
```

源码仍在上级目录 `keil5/`，由 `extra_script.py` 纳入编译。  
Keil 专用 `sys.c` 已用 `src/sys_gcc.c` 替代。
