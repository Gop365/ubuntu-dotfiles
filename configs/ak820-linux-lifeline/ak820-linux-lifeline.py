#!/usr/bin/env python3

"""
ak820-linux-lifeline

A small daemon that stops Microdia 2.4G USB dongles from dropping out on
Linux. These dongles ship with the Ajazz AK820 Pro and with a few other
budget keyboards, and they all share the same quirk.

Here is what happens. The dongle shows up as a composite HID device with a
handful of interfaces, and a couple of them are vendor specific. On Windows
something opens those interfaces right away and keeps reading from them, so
the host always has an interrupt IN transfer pending. On Linux nothing opens
them, the host stops sending those transfers, and after a while the 2.4G link
quietly falls asleep. In practice the keyboard freezes for a moment, or the
whole device disappears until you unplug it and plug it back in.

The fix is literally that: find the vendor interfaces, open them and keep
reading from them. Opening is what makes the kernel keep the interrupt IN
transfers running, reading just drains what comes back. Nothing gets written
to the device and no setting is changed, the link is simply kept warm.

Try it in the foreground first:

    sudo python3 ak820-linux-lifeline.py

Install it as a service so it is there on every boot:

    sudo ./install

Other dongles can have the same problem, so the IDs are configurable:

    sudo python3 ak820-linux-lifeline.py -v VENDOR -d DEVICE

And for everything else:

    python3 ak820-linux-lifeline.py --help

Based on microdia-fix by Artem K. (https://github.com/goodguyartem/microdia-fix),
MIT licensed. See the LICENSE file.
"""

import argparse
import logging
import os
import select
import signal
import time
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass
class Connection:
    """Something we have open and are reading from."""

    slot: str
    path: str
    fd: int


def hex_id(value):
    """
    Clean up a USB vendor or device ID.

    Accepts 0c45, 0C45 or 0x0c45 and hands back lowercase hex without the
    prefix. Anything else is refused right here, instead of turning into a
    device that is never found and no hint about why.
    """
    text = value.strip().lower()
    if text.startswith("0x"):
        text = text[2:]
    if not text or len(text) > 4 or any(char not in "0123456789abcdef" for char in text):
        raise argparse.ArgumentTypeError(f"expected 1 to 4 hex digits, got '{value}'")
    return text


def find_hidraws(vendor, device, interfaces=None, min_endpoints=2):
    """
    Look through /sys/class/hidraw for nodes that belong to vendor:device.

    We only want the vendor interfaces here. The keyboard and consumer report
    interfaces have a single endpoint, while the vendor ones have two (an
    interrupt IN plus an OUT), so counting the ep_* entries is enough to tell
    them apart.

    Returns {interface_number (str): "/dev/hidrawN"}.
    """
    vendor = vendor.lower()
    device = device.lower()
    hidraws = {}

    try:
        entries = sorted(os.listdir("/sys/class/hidraw"))
    except OSError:
        return hidraws

    for entry in entries:
        device_path = f"/sys/class/hidraw/{entry}/device"
        try:
            real_path = os.path.realpath(device_path)
        except OSError:
            continue

        # The last path component looks like 0003:0C45:FDFD.0015.
        hid_id = os.path.basename(real_path)
        parts = hid_id.split(":")
        if len(parts) < 3:
            continue

        vid = parts[1].lower()
        pid = parts[2].split(".")[0].lower()
        if vid != vendor or pid != device:
            continue

        # Its parent directory is the USB interface, named like 1-3:1.3,
        # where the number after the dot is the interface number.
        interface_dir = os.path.dirname(real_path)
        interface_name = os.path.basename(interface_dir)
        if ":" not in interface_name or "." not in interface_name:
            continue
        interface_num = interface_name.rsplit(".", 1)[-1]

        if interfaces and interface_num not in interfaces:
            continue

        # Count the endpoints. The interfaces we care about have an IN and an
        # OUT endpoint, the plain report interfaces have only one.
        try:
            endpoint_count = sum(
                name.startswith("ep_")
                for name in os.listdir(interface_dir)
            )
        except OSError:
            continue

        if endpoint_count >= min_endpoints:
            hidraws[interface_num] = f"/dev/{entry}"

    return hidraws


def open_connection(slot, path, connections):
    """Open a hidraw node non-blocking and remember it under slot."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except OSError as e:
        logger.info("Could not open %s: %s. Will retry.", path, e)
        return False

    connections[slot] = Connection(slot, path, fd)
    logger.info("Opened %s (fd=%d)", path, fd)
    return True


def close_connection(slot, connections):
    """Close a connection and forget about it."""
    con = connections.pop(slot, None)
    if con is None:
        return
    try:
        os.close(con.fd)
    except OSError:
        pass


def request_stop(signum, frame):
    # systemd stops the service with SIGTERM. Raising here sends it through the
    # same path as Ctrl+C, so the cleanup at the bottom of main still runs.
    raise KeyboardInterrupt


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter
    )

    parser.add_argument(
        "paths",
        nargs="*",
        help="Use an explicit /dev/hidrawN instead of auto-detecting."
    )
    parser.add_argument(
        "-v",
        "--vendor",
        type=hex_id,
        default="0c45",
        help="USB vendor ID in hex (default: 0c45)."
    )
    parser.add_argument(
        "-d",
        "--device",
        type=hex_id,
        default="fdfd",
        help="USB device ID in hex (default: fdfd)."
    )
    parser.add_argument(
        "-i",
        "--interfaces",
        default=None,
        help="Comma-separated interface numbers to restrict auto-detection to "
        '(for example "3,4"). Ignored when explicit paths are given. By default '
        "all interfaces with enough endpoints are used."
    )
    parser.add_argument(
        "-m",
        "--min-endpoints",
        type=int,
        default=2,
        help="How many endpoints an interface needs to be picked up (default: 2)."
    )
    parser.add_argument(
        "-r",
        "--rescan-interval",
        type=float,
        default=5.0,
        help="Seconds between rescans for new or lost devices (default: 5)."
    )
    parser.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        help="Only log warnings and errors."
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Also dump the raw reports read from the device."
    )

    args = parser.parse_args()

    if args.quiet:
        level = logging.WARNING
    elif args.debug:
        level = logging.DEBUG
    else:
        level = logging.INFO

    logging.basicConfig(
        level=level,
        format="[%(asctime)s] %(message)s",
        datefmt="%H:%M:%S"
    )

    interfaces = (
        {interface.strip() for interface in args.interfaces.split(",")}
        if args.interfaces
        else None
    )

    auto_detect = not args.paths
    # Open devices, keyed by slot. In auto mode a slot is an interface number,
    # with explicit paths the slot is the path itself.
    connections = {}
    # Paths we want but could not open yet, only used in explicit-path mode.
    missing = {}

    def rescan():
        if auto_detect:
            found = find_hidraws(args.vendor, args.device, interfaces, args.min_endpoints)
            for slot, path in found.items():
                con = connections.get(slot)
                if con is not None and con.path == path:
                    continue
                if con is not None:
                    # Same interface, different node: the device was
                    # re-enumerated and /dev/hidrawN changed under us.
                    logger.info("%s moved to %s, reopening.", con.path, path)
                    close_connection(slot, connections)
                open_connection(slot, path, connections)
        else:
            for slot, path in list(missing.items()):
                if open_connection(slot, path, connections):
                    del missing[slot]

    if auto_detect:
        logger.info(
            "Auto-detecting %s:%s interfaces with at least %d endpoints%s...",
            args.vendor,
            args.device,
            args.min_endpoints,
            f", restricted to {sorted(interfaces)}" if interfaces else ""
        )
        rescan()

        if not connections:
            logger.info(
                "Nothing matched yet, will keep looking every %gs.",
                args.rescan_interval
            )
    else:
        logger.info("Watching explicit paths: %s", ", ".join(args.paths))
        for path in args.paths:
            missing[path] = path
        rescan()

    signal.signal(signal.SIGTERM, request_stop)

    next_rescan = time.monotonic() + args.rescan_interval

    try:
        while True:
            now = time.monotonic()
            timeout = max(0.0, next_rescan - now)

            by_fd = {con.fd: con for con in connections.values()}
            if by_fd:
                readable, _, _ = select.select(list(by_fd), [], [], timeout)
            else:
                # Nothing is open, so just wait for the next scan.
                time.sleep(timeout)
                readable = []

            for fd in readable:
                con = by_fd[fd]
                try:
                    data = os.read(fd, 64)
                except OSError as e:
                    logger.info("Lost %s: %s. Will retry.", con.path, e)
                    close_connection(con.slot, connections)
                    if not auto_detect:
                        missing[con.slot] = con.path
                    continue

                if data:
                    logger.debug("%s: %s", con.path, data.hex())

            if time.monotonic() >= next_rescan:
                rescan()
                next_rescan = time.monotonic() + args.rescan_interval

    except KeyboardInterrupt:
        logger.info("Stopping...")

    finally:
        for slot in list(connections):
            close_connection(slot, connections)


if __name__ == "__main__":
    main()
