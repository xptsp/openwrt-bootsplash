# OpenWrt Boot Splash

`bootsplash` is a small OpenWrt package that draws a simple boot splash directly
to the Linux framebuffer. It displays an optional static background and an
orange progress bar, then clears the display when it exits. Pressing a key on
`tty1` skips the progress animation.

The package uses OpenWrt's `procd` service framework and declares a dependency
on `btrfs-progs`.

## Build

Place this package directory in an OpenWrt build tree (commonly under
`package/utils/bootsplash`), select **Utilities → bootsplash** in `make
menuconfig`, and build the package:

```sh
make menuconfig
make package/bootsplash/compile V=s
```

The resulting IPK can be installed on a compatible target with `opkg install`.

## Runtime behavior

At startup, the service waits briefly for `/dev/fb0`, reads framebuffer size
and pixel stride from `/sys/class/graphics/fb0`, and hides the cursor on
`/dev/tty1`. If `/etc/splash.raw` exists, it copies that image to the
framebuffer, then draws a progress bar about 82% down the screen. The animation
runs for 60 seconds by default and checks for a keypress every 0.2 seconds.

The service optionally reads a raw framebuffer image from `/etc/splash.raw`,
but this repository does not include or install one. To use a background,
provide a raw image at that path on the target. It must match the target's
resolution, pixel format, and row layout. The current implementation writes
four-byte BGRA pixels for the progress bar, so it expects a compatible
32-bit framebuffer.

The package installs its service script as `/etc/init.d/bootsplash` and its default
configuration at `/etc/config/bootsplash`. The configuration currently only
contains an empty `main` section; runtime settings are constants in the script.

## Requirements and limitations

- An OpenWrt target with a Linux framebuffer exposed as `/dev/fb0`.
- A usable `/dev/tty1` for cursor control and keypress detection.
- A 32-bit framebuffer for the progress bar's hard-coded BGRA pixels.
- An optional raw framebuffer background at `/etc/splash.raw`, supplied by
  the user.

The splash is a basic framebuffer animation, not a Plymouth theme. Display
initialization and framebuffer compatibility depend on the target device and
its kernel drivers.
