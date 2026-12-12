#!/usr/bin/env python3
import fcntl
import glob
import os
import select
import signal
import struct
import time

SPLASH_IMG = "/etc/splash.raw"
FB_DEV = "/dev/fb0"
FB_SYS = "/sys/class/graphics/fb0"
TTY_DEV = "/dev/tty1"

X11_LOCKS = (
    "/tmp/.X0-lock",
    "/tmp/.X11-unix/X0",
    "/chroot/tmp/.X0-lock",
    "/chroot/tmp/.X11-unix/X0",
)

TARGET_SIZE = "1920,1080"
TIMEOUT_SEC = 60.0

BAR_WIDTH = 800
BAR_HEIGHT = 10
BAR_Y = 980

# Colors in 32-bit BGRA format (Blue, Green, Red, Alpha)
BG_COLOR = b"\x33\x33\x33\xff"     # Dark gray track (#333333)
FG_COLOR = b"\x00\x99\xff\xff"     # Bright orange/amber fill (#FF9900)

# Linux VT ioctls (non-locking virtual terminal switch)
VT_ACTIVATE = 0x5606
VT_WAITACTIVE = 0x5607
SPLASH_VT = 2
DEFAULT_VT = 1

INPUT_EVENT_FMT = "llHHi"
INPUT_EVENT_SIZE = struct.calcsize(INPUT_EVENT_FMT)
EV_KEY = 0x01

input_fds = []
fb_fd = None
fb_total_bytes = 0
usb_power_saved = {}


def xorg_is_active():
    return any(os.path.exists(p) for p in X11_LOCKS)


def read_sys_int(name, default):
    try:
        with open(os.path.join(FB_SYS, name), "r") as f:
            return int(f.read().strip())
    except Exception:
        return default


def switch_vt(vt_num, hide_cursor=False):
    try:
        t_fd = os.open(TTY_DEV, os.O_RDWR | os.O_NOCTTY)
        fcntl.ioctl(t_fd, VT_ACTIVATE, vt_num)
        fcntl.ioctl(t_fd, VT_WAITACTIVE, vt_num)
        os.close(t_fd)

        vt_path = f"/dev/tty{vt_num}"
        if os.path.exists(vt_path):
            v_fd = os.open(vt_path, os.O_WRONLY | os.O_NOCTTY | os.O_NONBLOCK)
            if hide_cursor:
                os.write(v_fd, b"\033[?25l\033[2J\033[H")
            else:
                os.write(v_fd, b"\033[?25h")
            os.close(v_fd)
    except Exception:
        pass


def set_usb_awake(awake):
    global usb_power_saved
    if awake:
        for path in glob.glob("/sys/bus/usb/devices/*/power/control"):
            try:
                with open(path, "r") as f:
                    prev = f.read().strip()
                if prev != "on":
                    usb_power_saved[path] = prev
                    with open(path, "w") as f:
                        f.write("on\n")
            except Exception:
                pass
    else:
        for path, prev in usb_power_saved.items():
            try:
                with open(path, "w") as f:
                    f.write(prev + "\n")
            except Exception:
                pass
        usb_power_saved.clear()


def open_input_devices():
    fds = []
    for path in sorted(glob.glob("/dev/input/event*")):
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            fds.append(fd)
        except Exception:
            pass
    return fds


def cleanup(signum=None, frame=None):
    global input_fds, fb_fd, fb_total_bytes

    x_running = xorg_is_active()

    for fd in input_fds:
        try:
            os.close(fd)
        except Exception:
            pass
    input_fds = []

    if fb_fd is not None:
        try:
            if not x_running and fb_total_bytes > 0:
                os.pwrite(fb_fd, b"\x00" * fb_total_bytes, 0)
            os.close(fb_fd)
        except Exception:
            pass
        fb_fd = None

    set_usb_awake(False)

    # Restore cursor on tty2 and switch back to tty1 only if Xorg hasn't taken over
    if not x_running:
        try:
            v2_fd = os.open(f"/dev/tty{SPLASH_VT}", os.O_WRONLY | os.O_NOCTTY | os.O_NONBLOCK)
            os.write(v2_fd, b"\033[?25h")
            os.close(v2_fd)
        except Exception:
            pass
        switch_vt(DEFAULT_VT, hide_cursor=False)

    os._exit(0)


def wait_for_framebuffer(timeout=10.0):
    deadline = time.monotonic() + timeout
    vsize_path = os.path.join(FB_SYS, "virtual_size")
    while time.monotonic() < deadline:
        if os.path.exists(FB_DEV) and os.path.exists(vsize_path):
            try:
                with open(vsize_path, "r") as f:
                    if f.read().strip() == TARGET_SIZE:
                        return True
            except Exception:
                pass
        time.sleep(0.1)
    return os.path.exists(FB_DEV)


def draw_bar(fd, width, stride, bpp, filled_px):
    filled_px = max(0, min(BAR_WIDTH, filled_px))
    unfilled_px = BAR_WIDTH - filled_px
    row_bytes = (FG_COLOR * filled_px) + (BG_COLOR * unfilled_px)
    bar_x = (width - BAR_WIDTH) // 2

    for y in range(BAR_Y, BAR_Y + BAR_HEIGHT):
        offset = (y * stride) + (bar_x * bpp)
        os.pwrite(fd, row_bytes, offset)


def check_key_event(fd):
    try:
        data = os.read(fd, INPUT_EVENT_SIZE * 16)
        for i in range(0, len(data) - INPUT_EVENT_SIZE + 1, INPUT_EVENT_SIZE):
            _, _, ev_type, code, value = struct.unpack_from(INPUT_EVENT_FMT, data, i)
            if ev_type == EV_KEY and value == 1:
                return True
    except BlockingIOError:
        pass
    except Exception:
        pass
    return False


def main():
    global input_fds, fb_fd, fb_total_bytes

    if not os.path.isfile(SPLASH_IMG) or xorg_is_active():
        return

    signal.signal(signal.SIGTERM, cleanup)
    signal.signal(signal.SIGINT, cleanup)

    if not wait_for_framebuffer(10.0):
        return

    try:
        with open(os.path.join(FB_SYS, "virtual_size"), "r") as f:
            width, height = map(int, f.read().strip().split(","))
    except Exception:
        width, height = 1920, 1080

    bpp = read_sys_int("bits_per_pixel", 32) // 8
    stride = read_sys_int("stride", width * bpp)
    img_row_bytes = width * bpp
    fb_total_bytes = height * stride

    try:
        set_usb_awake(True)

        # Switch active VT to tty2 so procd/login.sh output on tty1 cannot bleed over splash
        switch_vt(SPLASH_VT, hide_cursor=True)

        input_fds = open_input_devices()

        fb_fd = os.open(FB_DEV, os.O_WRONLY)
        with open(SPLASH_IMG, "rb") as src:
            if stride == img_row_bytes:
                os.pwrite(fb_fd, src.read(fb_total_bytes), 0)
            else:
                for y in range(height):
                    row = src.read(img_row_bytes)
                    if len(row) < img_row_bytes:
                        break
                    os.pwrite(fb_fd, row, y * stride)

        draw_bar(fb_fd, width, stride, bpp, 0)

        start_time = time.monotonic()
        last_filled = -1

        while True:
            if xorg_is_active():
                break

            elapsed = time.monotonic() - start_time
            if elapsed >= TIMEOUT_SEC:
                draw_bar(fb_fd, width, stride, bpp, BAR_WIDTH)
                break

            filled = int((elapsed / TIMEOUT_SEC) * BAR_WIDTH)
            if filled != last_filled:
                draw_bar(fb_fd, width, stride, bpp, filled)
                last_filled = filled

            remaining = TIMEOUT_SEC - elapsed
            wait_time = min(0.05, max(0.0, remaining))
            rlist, _, _ = select.select(input_fds, [], [], wait_time)

            if any(check_key_event(fd) for fd in rlist):
                break

    except Exception as e:
        with open("/tmp/bootsplash.err", "w") as err_f:
            err_f.write(f"{type(e).__name__}: {e}\n")
    finally:
        cleanup()


if __name__ == "__main__":
    main()
