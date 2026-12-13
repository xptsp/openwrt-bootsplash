# OpenWrt Boot Splash

`bootsplash` is a Python framebuffer splash service for OpenWrt. It loads a
background image, optionally draws a progress bar, and exits when a key is
pressed or its configured duration expires. The service is managed by
`procd`.

## Build and install

Place this package directory in an OpenWrt build tree (for example,
`package/utils/bootsplash`), select **Utilities → bootsplash** in `make
menuconfig`, and build it:

```sh
make menuconfig
make package/bootsplash/compile V=s
```

Install the resulting IPK on the target with `opkg install`. The package
depends on `python3-pillow`, installs `/usr/bin/bootsplash.py`,
`/etc/init.d/bootsplash`, and `/etc/config/bootsplash`, and enables the service
after installation.

## Image and configuration

The default image is `/etc/splash.png`. Supported image formats are PNG, JPEG,
and WebP; a raw 32-bit BGRA image (`.raw`) is also supported. Pillow converts
images to BGRA and resizes non-raw images to the detected framebuffer
resolution. Raw images are read as-is and must already match that resolution
and its 32-bit pixel layout. Place an image on the target; the package does
not include one. The `image` setting can point to a different image path.

Edit `/etc/config/bootsplash` to configure the service. The installed default
file contains these UCI sections:

- `bootsplash.main`: `enabled`, `image`, `chroot_dir`, `keep_usb_awake`,
  `target_width`, `target_height`, `fb_wait_timeout`, `duration`, `splash_vt`,
  and `default_vt`.
- `bootsplash.bar`: `enabled`, `width`, `height`, `y`, `bg_color`, and
  `fg_color` (colors use `#RRGGBB`).

The defaults use a 1920×1080 target, wait up to 10 seconds for the framebuffer,
show a centered 800×10 pixel bar at y=980 for up to 60 seconds, and use VT 2
for the splash before returning to VT 1. Set `target_width` or `target_height`
to `0` to accept the framebuffer size without waiting for a particular
resolution. Restart the service after changing its configuration.

## Runtime behavior and requirements

The service starts only when a configured or recognized image exists. It skips
the splash while an active X server is detected from an X lock file or while a
Wayland socket is present, checking both the host and the configured chroot
locations. It requires `/dev/fb0`, framebuffer sysfs information, a compatible
32-bit framebuffer, and usable virtual terminals. Any key press detected on
`/dev/input/event*` dismisses the splash. USB devices are kept awake while it
runs by default; their prior power settings are restored on exit. Set
`keep_usb_awake` to `0` to disable this behavior.

On exit, the service clears the framebuffer and returns to the configured
default VT unless a display server has started. Errors are written to
`/tmp/bootsplash.err`. Framebuffer and boot behavior depend on the target's
kernel driver and boot configuration; the progress bar position may need
adjustment for resolutions other than 1920×1080.
