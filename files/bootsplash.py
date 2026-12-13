#!/usr/bin/env python3
import fcntl
import glob
import os
import select
import signal
import struct
import time
from PIL import Image

SPLASH_CANDIDATES = (
    "/etc/splash.png",
    "/etc/splash.jpg",
    "/etc/splash.jpeg",
    "/etc/splash.webp",
    "/etc/splash.raw",
)
FB_DEV = "/dev/fb0"
FB_SYS = "/sys/class/graphics/fb0"
TTY_DEV = "/dev/tty1"

def env_int(name, default):
    try:
        return int(os.environ.get(name, default))
    except Exception:
        return default

def env_float(name, default):
    try:
        return float(os.environ.get(name, default))
    except Exception:
        return default

def hex_to_bgra(hex_str, default=b"\x33\x33\x33\xff"):
    s = hex_str.strip().lstrip("#")
    if len(s) == 6:
        try:
            r = int(s[0:2], 16)
            g = int(s[2:4], 16)
            b = int(s[4:6], 16)
            return bytes((b, g, r, 0xFF))
        except ValueError:
            pass
    return default

# Configurable options (via UCI / environment variables)
CONFIG_IMAGE = os.environ.get("SPLASH_IMAGE", "").strip()
SCALE_MODE = os.environ.get("SPLASH_SCALE_MODE", "stretch").strip().lower()
CHROOT_DIR = os.environ.get("SPLASH_CHROOT_DIR", "/chroot").strip().rstrip("/")
KEEP_USB_AWAKE = env_int("SPLASH_KEEP_USB_AWAKE", 1) == 1
TARGET_WIDTH = env_int("SPLASH_TARGET_WIDTH", 1920)
TARGET_HEIGHT = env_int("SPLASH_TARGET_HEIGHT", 1080)
FB_WAIT_TIMEOUT = env_float("SPLASH_FB_WAIT", 10.0)
TIMEOUT_SEC = env_float("SPLASH_DURATION", 60.0)
SPLASH_VT = env_int("SPLASH_VT", 2)
DEFAULT_VT = env_int("SPLASH_DEFAULT_VT", 1)

BAR_ENABLED = env_int("SPLASH_BAR_ENABLED", 1) == 1
BAR_WIDTH = env_int("SPLASH_BAR_WIDTH", 800)
BAR_HEIGHT = env_int("SPLASH_BAR_HEIGHT", 10)
BAR_Y = env_int("SPLASH_BAR_Y", 980)
BG_COLOR = hex_to_bgra(os.environ.get("SPLASH_BAR_BG", "#333333"), b"\x33\x33\x33\xff")
FG_COLOR = hex_to_bgra(os.environ.get("SPLASH_BAR_FG", "#FF9900"), b"\x00\x99\xff\xff")

# Linux VT ioctls (non-locking virtual terminal switch)
VT_ACTIVATE = 0x5606
VT_WAITACTIVE = 0x5607

INPUT_EVENT_FMT = "llHHi"
INPUT_EVENT_SIZE = struct.calcsize(INPUT_EVENT_FMT)
EV_KEY = 0x01

input_fds = []
fb_fd = None
fb_total_bytes = 0
usb_power_saved = {}

def find_splash_image():
    if CONFIG_IMAGE and os.path.isfile(CONFIG_IMAGE):
        return CONFIG_IMAGE
    for path in SPLASH_CANDIDATES:
        if os.path.isfile(path):
            return path
    return None

def load_bgra_bytes(path, width, height):
    if path.endswith(".raw"):
        with open(path, "rb") as f:
            return f.read(width * height * 4)

    with Image.open(path) as img:
        rgba = img.convert("RGBA")
        src_w, src_h = rgba.size

        if (src_w, src_h) == (width, height):
            canvas = rgba
        elif SCALE_MODE == "fit":
            scale = min(width / src_w, height / src_h)
            new_w = max(1, int(round(src_w * scale)))
            new_h = max(1, int(round(src_h * scale)))
            resized = rgba.resize((new_w, new_h), Image.Resampling.BILINEAR)
            canvas = Image.new("RGBA", (width, height), (0, 0, 0, 255))
            canvas.paste(resized, ((width - new_w) // 2, (height - new_h) // 2))
        elif SCALE_MODE == "fill":
            scale = max(width / src_w, height / src_h)
            new_w = max(1, int(round(src_w * scale)))
            new_h = max(1, int(round(src_h * scale)))
            resized = rgba.resize((new_w, new_h), Image.Resampling.BILINEAR)
            left = (new_w - width) // 2
            top = (new_h - height) // 2
            canvas = resized.crop((left, top, left + width, top + height))
        elif SCALE_MODE == "center":
            canvas = Image.new("RGBA", (width, height), (0, 0, 0, 255))
            if src_w > width or src_h > height:
                left = max(0, (src_w - width) // 2)
                top = max(0, (src_h - height) // 2)
                rgba = rgba.crop((left, top, left + min(src_w, width), top + min(src_h, height)))
                src_w, src_h = rgba.size
            canvas.paste(rgba, ((width - src_w) // 2, (height - src_h) // 2))
        else:
            # Default: "stretch"
            canvas = rgba.resize((width, height), Image.Resampling.BILINEAR)

        return canvas.tobytes("raw", "BGRA")

def display_server_is_active():
    search_roots = ["/tmp"]
    if CHROOT_DIR:
        search_roots.append(f"{CHROOT_DIR}/tmp")

    # 1. Check any Xorg lock file (.X0-lock, .X1-lock, etc.) and verify its PID is alive
    for root in search_roots:
        for lock_path in glob.glob(f"{root}/.X*-lock"):
            try:
                with open(lock_path, "r") as f:
                    pid = int(f.read().strip())
                if os.path.exists(f"/proc/{pid}"):
                    return True
            except Exception:
                pass

    # 2. Check Wayland sockets on host or chroot
    wayland_globs = ["/run/user/*/wayland-*"]
    if CHROOT_DIR:
        wayland_globs.append(f"{CHROOT_DIR}/run/user/*/wayland-*")

    for pattern in wayland_globs:
        if glob.glob(pattern):
            return True

    return False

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
    if not KEEP_USB_AWAKE:
        return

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

    display_active = display_server_is_active()

    for fd in input_fds:
        try:
            os.close(fd)
        except Exception:
            pass
    input_fds = []

    if fb_fd is not None:
        try:
            if not display_active and fb_total_bytes > 0:
                os.pwrite(fb_fd, b"\x00" * fb_total_bytes, 0)
            os.close(fb_fd)
        except Exception:
            pass
        fb_fd = None

    set_usb_awake(False)

    if not display_active:
        try:
            v2_fd = os.open(f"/dev/tty{SPLASH_VT}", os.O_WRONLY | os.O_NOCTTY | os.O_NONBLOCK)
            os.write(v2_fd, b"\033[?25h")
            os.close(v2_fd)
        except Exception:
            pass
        switch_vt(DEFAULT_VT, hide_cursor=False)

    os._exit(0)

def wait_for_framebuffer(timeout):
    deadline = time.monotonic() + timeout
    vsize_path = os.path.join(FB_SYS, "virtual_size")
    target_str = f"{TARGET_WIDTH},{TARGET_HEIGHT}" if (TARGET_WIDTH > 0 and TARGET_HEIGHT > 0) else ""

    while time.monotonic() < deadline:
        if os.path.exists(FB_DEV) and os.path.exists(vsize_path):
            if not target_str:
                return True
            try:
                with open(vsize_path, "r") as f:
                    if f.read().strip() == target_str:
                        return True
            except Exception:
                pass
        time.sleep(0.1)
    return os.path.exists(FB_DEV)

def draw_bar(fd, width, height, stride, bpp, filled_px):
    if not BAR_ENABLED or BAR_WIDTH <= 0 or BAR_HEIGHT <= 0:
        return
    bar_w = min(BAR_WIDTH, width)
    filled_px = max(0, min(bar_w, filled_px))
    unfilled_px = bar_w - filled_px
    row_bytes = (FG_COLOR * filled_px) + (BG_COLOR * unfilled_px)
    bar_x = max(0, (width - bar_w) // 2)
    max_y = min(height, BAR_Y + BAR_HEIGHT)

    for y in range(max(0, BAR_Y), max_y):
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

    splash_path = find_splash_image()
    if not splash_path or display_server_is_active():
        return

    signal.signal(signal.SIGTERM, cleanup)
    signal.signal(signal.SIGINT, cleanup)

    if not wait_for_framebuffer(FB_WAIT_TIMEOUT):
        return

    try:
        with open(os.path.join(FB_SYS, "virtual_size"), "r") as f:
            width, height = map(int, f.read().strip().split(","))
    except Exception:
        width = TARGET_WIDTH if TARGET_WIDTH > 0 else 1920
        height = TARGET_HEIGHT if TARGET_HEIGHT > 0 else 1080

    bpp = read_sys_int("bits_per_pixel", 32) // 8
    bpp = read_sys_int("bits_per_pixel", 32) // 8
    stride = read_sys_int("stride", width * bpp)
    img_row_bytes = width * bpp
    fb_total_bytes = height * stride

    try:
        bgra_data = load_bgra_bytes(splash_path, width, height)

        set_usb_awake(True)
        switch_vt(SPLASH_VT, hide_cursor=True)
        input_fds = open_input_devices()

        fb_fd = os.open(FB_DEV, os.O_WRONLY)
        if stride == img_row_bytes:
            os.pwrite(fb_fd, bgra_data, 0)
        else:
            for y in range(height):
                start = y * img_row_bytes
                row = bgra_data[start:start + img_row_bytes]
                if len(row) < img_row_bytes:
                    break
                os.pwrite(fb_fd, row, y * stride)

        draw_bar(fb_fd, width, height, stride, bpp, 0)

        start_time = time.monotonic()
        last_filled = -1
        bar_w = min(BAR_WIDTH, width)

        while True:
            if display_server_is_active():
                break

            elapsed = time.monotonic() - start_time
            if elapsed >= TIMEOUT_SEC:
                draw_bar(fb_fd, width, height, stride, bpp, bar_w)
                break

            if BAR_ENABLED and TIMEOUT_SEC > 0:
                filled = int((elapsed / TIMEOUT_SEC) * bar_w)
                if filled != last_filled:
                    draw_bar(fb_fd, width, height, stride, bpp, filled)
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
