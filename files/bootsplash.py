#!/usr/bin/env python3
import fcntl
import glob
import os
import select
import signal
import struct
import sys
import termios
import time
import tty

SPLASH_IMG = "/etc/splash.raw"
FB_DEV = "/dev/fb0"
FB_SYS = "/sys/class/graphics/fb0"
TTY_DEV = "/dev/tty1"

TARGET_SIZE = "1920,1080"
TIMEOUT_SEC = 60.0

BAR_WIDTH = 800
BAR_HEIGHT = 10
BAR_Y = 980

# Colors in 32-bit BGRA format (Blue, Green, Red, Alpha)
BG_COLOR = b"\x33\x33\x33\xff"     # Dark gray track (#333333)
FG_COLOR = b"\x00\x99\xff\xff"     # Bright orange/amber fill (#FF9900)

KDSETMODE = 0x4B3A
KD_TEXT = 0x00
KD_GRAPHICS = 0x01

INPUT_EVENT_FMT = "llHHi"
INPUT_EVENT_SIZE = struct.calcsize(INPUT_EVENT_FMT)
EV_KEY = 0x01
EVIOCGRAB = 0x40044590

tty_fd = None
orig_termios = None
input_fds = []
fb_fd = None
fb_total_bytes = 0
usb_power_saved = {}


def read_sys_int(name, default):
    try:
        with open(os.path.join(FB_SYS, name), "r") as f:
            return int(f.read().strip())
    except Exception:
        return default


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
            try:
                fcntl.ioctl(fd, EVIOCGRAB, 1)
            except Exception:
                pass
            fds.append(fd)
        except Exception:
            pass
    return fds


def restore_console(signum=None, frame=None):
    global tty_fd, orig_termios, input_fds, fb_fd, fb_total_bytes

    # 1. Wipe /dev/fb0 black immediately so stale splash pixels don't linger
    if fb_fd is not None:
        try:
            if fb_total_bytes > 0:
                os.pwrite(fb_fd, b"\x00" * fb_total_bytes, 0)
            os.close(fb_fd)
        except Exception:
            pass
        fb_fd = None

    # 2. Release exclusive keyboard grabs
    for fd in input_fds:
        try:
            fcntl.ioctl(fd, EVIOCGRAB, 0)
        except Exception:
            pass
        try:
            os.close(fd)
        except Exception:
            pass
    input_fds = []

    # 3. Restore USB power control settings
    set_usb_awake(False)

    # 4. Restore tty1 to text mode and force immediate console redraw
    if tty_fd is not None:
        try:
            fcntl.ioctl(tty_fd, KDSETMODE, KD_TEXT)
        except Exception:
            pass
        if orig_termios is not None:
            try:
                termios.tcsetattr(tty_fd, termios.TCSANOW, orig_termios)
            except Exception:
                pass
        try:
            os.write(tty_fd, b"\033[?25h\033[2J\033[H\n")
            os.close(tty_fd)
        except Exception:
            pass
        tty_fd = None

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
    global tty_fd, orig_termios, input_fds, fb_fd, fb_total_bytes

    if not os.path.isfile(SPLASH_IMG):
        return

    signal.signal(signal.SIGTERM, restore_console)
    signal.signal(signal.SIGINT, restore_console)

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
        # 1. Keep USB HID keyboards awake so the very first keypress isn't lost to wake-up
        set_usb_awake(True)

        # 2. Switch tty1 to KD_GRAPHICS
        tty_fd = os.open(TTY_DEV, os.O_RDWR | os.O_NOCTTY)
        orig_termios = termios.tcgetattr(tty_fd)
        tty.setraw(tty_fd)
        termios.tcflush(tty_fd, termios.TCIFLUSH)
        fcntl.ioctl(tty_fd, KDSETMODE, KD_GRAPHICS)

        # 3. Grab /dev/input/event* exclusively so login.sh never steals a keypress
        input_fds = open_input_devices()
        watch_fds = list(input_fds) + [tty_fd]

        # 4. Write the splash image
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

        # 5. Draw empty progress bar track immediately
        draw_bar(fb_fd, width, stride, bpp, 0)

        # 6. Animate progress bar over 60s while listening for a single keypress
        start_time = time.monotonic()
        last_filled = -1

        while True:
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
            rlist, _, _ = select.select(watch_fds, [], [], wait_time)

            dismissed = False
            for fd in rlist:
                if fd == tty_fd:
                    os.read(tty_fd, 1)
                    dismissed = True
                    break
                elif check_key_event(fd):
                    dismissed = True
                    break

            if dismissed:
                break

    except Exception as e:
        with open("/tmp/bootsplash.err", "w") as err_f:
            err_f.write(f"{type(e).__name__}: {e}\n")
    finally:
        restore_console()


if __name__ == "__main__":
    main()
