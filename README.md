# OpenWrt Boot Splash

`bootsplash` is a small OpenWrt package that displays a raw image and a timed
progress bar on the Linux framebuffer during startup. It is implemented in
Python and managed as a `procd` service.

## Build and install

Place this package directory in an OpenWrt build tree (for example,
`package/utils/bootsplash`), select **Utilities → bootsplash** in `make
menuconfig`, and build it:

```sh
make menuconfig
make package/bootsplash/compile V=s
```

Install the resulting IPK on the target with `opkg install`. The package
depends on `python3-light`.

## Configure the splash image

The service starts only when `/etc/splash.raw` exists. Supply that file on the
target; the package does not include or install a background image. It must be
a raw framebuffer image matching the target's resolution, pixel format, and
row layout. The progress bar is written as four-byte BGRA pixels, so a
compatible 32-bit framebuffer is required.

The package installs `/usr/bin/bootsplash.py` and the init script
`/etc/init.d/bootsplash`. The source tree also contains an empty
`files/bootsplash.config`, but the package does not install it. There are no
runtime configuration options; the image path, target size, bar dimensions,
and animation duration are constants in the Python script.

## Runtime behavior

At startup, the service checks for `/etc/splash.raw` and skips the splash if an
Xorg lock/socket is detected. It waits up to ten seconds for `/dev/fb0` and
`/sys/class/graphics/fb0/virtual_size`, preferring a `1920,1080` framebuffer.
It switches to `tty2`, hides its cursor, temporarily sets USB devices to stay
awake, copies the image to the framebuffer, and draws a centered 800-by-10
pixel progress bar at vertical position 980. The bar fills over 60 seconds.
Pressing any key detected through `/dev/input/event*` ends the animation.

On exit, the service clears the framebuffer, restores USB power settings, and
switches back to `tty1` unless Xorg has started. Errors caught during drawing
or input handling are written to `/tmp/bootsplash.err`.

## Requirements and limitations

- An OpenWrt target with `/dev/fb0` and framebuffer sysfs information.
- A compatible 32-bit framebuffer; the progress bar uses fixed BGRA pixels.
- `/dev/tty1`, `/dev/tty2`, and input event devices for VT and key handling.
- A correctly formatted raw background image installed at `/etc/splash.raw`.
- The fixed bar position and 1920x1080 preferred size may need adjustment for
  other display resolutions.

This is a basic framebuffer animation, not a Plymouth theme. Display behavior
depends on the target's framebuffer driver and boot configuration.
